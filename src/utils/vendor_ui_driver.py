from __future__ import annotations

import time
import os
from dataclasses import dataclass, field
from typing import Optional, Tuple, List, Dict

from pywinauto import Application, mouse
from pywinauto.findwindows import ElementNotFoundError
from pywinauto.keyboard import send_keys

from .charfile_parser import get_metrics_with_cache, get_scroll_plan

try:
    import win32gui  # type: ignore
    import win32con  # type: ignore
    import win32api  # type: ignore
except Exception:  # pragma: no cover
    win32gui = None  # type: ignore
    win32con = None  # type: ignore
    win32api = None  # type: ignore


@dataclass
class UIDriverConfig:
    exe_path: Optional[str] = None
    title_re: str = r".*(VJ-RT1|WH-VJ1000).*"
    root_dir: Optional[str] = None
    y_offset: int = 0
    x_margin_px: int = 20
    monitor_timeout_s: float = 3.0
    # 可调视窗可见列数（用于滚动/定位计算，默认约 123）
    viewport_cols: Optional[int] = None
    frame_titles: Dict[str, str] = field(default_factory=lambda: {
        'realtime': '实时元素',
        'insert': '插入元素',
        'info': '信息处置',
    })
    # 滚动行为：是否滚到“文件末尾”（默认 False，按内容尾部+1 更快）
    scroll_to_file_end: bool = False
    # 快速翻页：先 HOME，再 PageRight × P，最后 RIGHT × R；失败退化为 RIGHT × N
    fast_page: bool = True
    # 仅翻页不逐行精调（使目标更靠近最后内容列，不再“再挪一点点”）
    page_only: bool = False
    # 插入点击位置（水平）微调：落点列内比例与向内容侧的偏移
    tail_click_inner_ratio: float = 0.45  # 列内 0.0..1.0（越小越靠左，建议 0.35~0.5）
    tail_click_extra_left_cols: int = 0   # 在自动计算的内容列基础上，向左再偏移的列数
    # 是否使用 WM_HSCROLL 的 THUMBPOSITION 绝对定位（部分控件不支持，默认关闭）
    use_thumb_position: bool = False


class VendorUIDriver:
    def __init__(self, cfg: UIDriverConfig) -> None:
        self.cfg = cfg
        self.app: Optional[Application] = None
        self.win = None
        self._viewport_cols_default = 123
        try:
            if getattr(self.cfg, 'viewport_cols', None):
                vc = int(getattr(self.cfg, 'viewport_cols'))
                if vc > 0:
                    self._viewport_cols_default = vc
        except Exception:
            pass
        try:
            self._t0 = time.perf_counter()
        except Exception:
            self._t0 = time.time()
        # 缓存最近一次识别到的网格 hwnd，避免重复深枚举
        self._grid_hwnd_cached: Optional[int] = None

    def _ts(self) -> str:
        try:
            return f"{time.perf_counter() - self._t0:.3f}s"
        except Exception:
            return f"{time.time() - self._t0:.3f}s"

    # 统一 sleep：受 cfg.sleep_scale 影响
    def _sleep(self, seconds: float) -> None:
        try:
            scale = float(getattr(self.cfg, 'sleep_scale', 1.0))
        except Exception:
            scale = 1.0
        dur = max(0.0, seconds * scale)
        # use real sleep; avoid recursion
        time.sleep(dur)

    # --- app/window ---
    def ensure_app(self) -> None:
        print(f"[drv][{self._ts()}] ensure_app: title_re={self.cfg.title_re} exe={self.cfg.exe_path}")
        try:
            self.app = Application(backend="win32").connect(title_re=self.cfg.title_re, timeout=3)
        except Exception:
            if not self.cfg.exe_path:
                raise RuntimeError("exe_path not set, and no running window found")
            self.app = Application(backend="win32").start(self.cfg.exe_path)
            self._sleep(1.0)
        self.win = self.app.window(title_re=self.cfg.title_re)
        self.win.wait("ready", timeout=15)
        try:
            self.win.set_focus()
        except Exception:
            pass
        try:
            handle = getattr(self.win, 'handle', None)
        except Exception:
            handle = None
        print(f"[drv][{self._ts()}] main window handle={hex(handle) if handle else handle}")

    # --- selectors ---
    def _frame(self, key: str):
        title = self.cfg.frame_titles.get(key)
        if not title:
            raise KeyError(f"未知 frame key: {key}")
        try:
            alias_map = {
                # 仅保留正确中文别名（不再考虑乱码）
                'info': ['信息处置', '信息处理', '信息'],
                'insert': ['插入元素', '插入', '元素'],
                'realtime': ['实时元素', '实时'],
            }
            candidates = [title] + [t for t in alias_map.get(key, []) if t != title]
            for t in candidates:
                try:
                    return self.win.child_window(title=t, class_name='ThunderRT6Frame')
                except Exception:
                    continue
            # fallback: first ThunderRT6Frame
            return self.win.child_window(class_name='ThunderRT6Frame')
        except ElementNotFoundError as e:
            raise RuntimeError(f"找不到分区框架: {title} (ThunderRT6Frame)") from e

    def _btn(self, parent, caption: str):
        return parent.child_window(title=caption, class_name='ThunderRT6CommandButton').wait('enabled', timeout=5)

    def _textbox_by_index(self, parent, idx: int):
        return parent.child_window(class_name='ThunderRT6TextBox', found_index=idx).wait('exists', timeout=5)

    def _combo_by_index(self, parent, idx: int):
        return parent.child_window(class_name='ThunderRT6ComboBox', found_index=idx).wait('exists', timeout=5)

    def _grid(self, parent, *, fast: bool = False):
        # 优先使用缓存 hwnd（必须仍然有效且类名包含 flex/grid）
        if win32gui and self._grid_hwnd_cached:
            try:
                if win32gui.IsWindow(self._grid_hwnd_cached):
                    cls = (win32gui.GetClassName(self._grid_hwnd_cached) or '').lower()
                    if any(k in cls for k in ['flex', 'grid']):
                        return self.app.window(handle=self._grid_hwnd_cached)
            except Exception:
                pass

        # 限定在给定 parent 子树内做一次轻量枚举（比全窗体快很多）
        if not (win32gui and getattr(parent, 'wrapper_object', None)):
            # 回退到 pywinauto 的 exists 检查（极短超时）
            try:
                spec = parent.child_window(class_name='VSFlexGridL')
                if spec.exists(timeout=0.2):
                    return spec
            except Exception:
                pass
            try:
                spec = parent.child_window(class_name_re='VSFlexGrid.*')
                if spec.exists(timeout=0.2):
                    return spec
            except Exception:
                pass
            raise ElementNotFoundError('VSFlexGrid not found')

        try:
            ph = None
            try:
                ph = parent.wrapper_object().handle
            except Exception:
                pass
            if not ph:
                # 最后退：使用主窗体（性能稍差）
                ph = getattr(self.win, 'handle', None)
            if not ph:
                raise RuntimeError('no parent handle for grid search')

            preferred = ['VSFlexGridL', 'VSFlexGrid', 'VSFlexGridWndClass', 'MSFlexGrid']
            found: Optional[int] = None

            def enum_children(root):
                out: List[int] = []
                if not win32gui:
                    return out
                seen: set[int] = set()
                stack = [root]
                while stack:
                    nh = stack.pop()
                    def _cb(h, lp):
                        if h not in seen:
                            seen.add(h)
                            out.append(h)
                            stack.append(h)
                        return True
                    try:
                        win32gui.EnumChildWindows(nh, _cb, None)
                    except Exception:
                        pass
                return out

            for h in enum_children(ph):
                try:
                    cls = win32gui.GetClassName(h)
                except Exception:
                    continue
                if cls in preferred:
                    found = h
                    break
            if found is None:
                for h in enum_children(ph):
                    try:
                        low = win32gui.GetClassName(h).lower()
                    except Exception:
                        continue
                    if any(k in low for k in ['vsflexgrid', 'flex', 'grid']):
                        found = h
                        break
            if found:
                self._grid_hwnd_cached = found
                return self.app.window(handle=found)

            # 兜底：若子树未找到且 parent 不是主窗体，切换到主窗体句柄再枚举一次
            try:
                root_main = getattr(self.win, 'handle', None)
            except Exception:
                root_main = None
            if root_main and ph and root_main != ph:
                for h in enum_children(root_main):
                    try:
                        cls = win32gui.GetClassName(h)
                    except Exception:
                        continue
                    if cls in preferred:
                        self._grid_hwnd_cached = h
                        return self.app.window(handle=h)
                for h in enum_children(root_main):
                    try:
                        low = win32gui.GetClassName(h).lower()
                    except Exception:
                        continue
                    if any(k in low for k in ['vsflexgrid', 'flex', 'grid']):
                        self._grid_hwnd_cached = h
                        return self.app.window(handle=h)
        except Exception:
            pass
        raise ElementNotFoundError('VSFlexGrid not found')

    # --- file and input ---
    def open_char_file(self, full_path: str) -> None:
        # 唤起“打开”对话框（多路径兜底：按钮 → 菜单 Alt+F,O → Ctrl+O）
        try:
            # 先确保主窗体置前
            try:
                if win32gui and getattr(self.win, 'handle', None):
                    win32gui.SetForegroundWindow(self.win.handle)  # type: ignore[attr-defined]
            except Exception:
                pass
            self.win.set_focus()

            opened = False
            # 1) 优先点击信息区中的“载入信息”按钮
            try:
                frm = self._frame('info')
                try:
                    self._btn(frm, '载入信息').click_input(); opened = True
                    print("[drv] open_char_file: clicked '载入信息'")
                except Exception:
                    opened = False
            except Exception:
                opened = False

            # 1b) 若未命中，则遍历按钮（仅精确匹配“载入信息”）
            if not opened:
                try:
                    frm = self._frame('info')
                    wr = frm.wrapper_object()
                    cands = []
                    try:
                        cands = wr.descendants(class_name='ThunderRT6CommandButton')
                    except Exception:
                        cands = []
                    for b in cands:
                        try:
                            txt = ''
                            try:
                                txt = b.window_text()
                            except Exception:
                                pass
                            if str(txt) == '载入信息':
                                b.click_input(); opened = True
                                print(f"[drv] open_char_file: clicked button '{txt}'")
                                break
                        except Exception:
                            continue
                    if not opened:
                        # 在主窗体范围内再扫描一次
                        try:
                            cands = self.win.wrapper_object().descendants(class_name='ThunderRT6CommandButton')
                        except Exception:
                            cands = []
                        for b in cands:
                            try:
                                txt = ''
                                try:
                                    txt = b.window_text()
                                except Exception:
                                    pass
                                if str(txt) == '载入信息':
                                    b.click_input(); opened = True
                                    print(f"[drv] open_char_file: clicked button(main) '{txt}'")
                                    break
                            except Exception:
                                continue
                except Exception:
                    pass

            # 不使用菜单热键兜底（Alt+F,O / Ctrl+O），若按钮未打开则直接返回
            if not opened:
                print('[drv] open_char_file: open-dialog by button failed; skip hotkey fallback')
                return

            self._sleep(0.2)
        except Exception:
            pass
        try:
            print(f"[drv][{self._ts()}] open_char_file: wait dialog ...")
            dlg = self.app.window(class_name='#32770')
            dlg.wait('exists', timeout=2)
            dlg.wait('ready', timeout=2)
            try:
                if win32gui and hasattr(dlg, 'handle'):
                    win32gui.SetForegroundWindow(dlg.handle)  # type: ignore[attr-defined]
            except Exception:
                pass
            try:
                dlg.set_focus()
            except Exception:
                pass

            # 仅对“文件名”Edit 发送输入，避免对话框级别按键导致系统提示音
            used_edit = None
            try:
                ed = dlg.child_window(class_name='Edit').wait('exists', timeout=5).wrapper_object()
                ed.set_focus(); ed.set_edit_text(full_path)
                cur = str(ed.window_text()).strip().strip('"\t ')
                if cur:
                    used_edit = ed
            except Exception:
                pass
            if used_edit is None:
                try:
                    edits = dlg.wrapper_object().descendants(class_name='Edit')
                except Exception:
                    edits = []
                for ed in reversed(edits):
                    try:
                        ed.set_focus(); ed.set_edit_text(full_path)
                        cur = str(ed.window_text()).strip().strip('"\t ')
                        if cur:
                            used_edit = ed
                            break
                    except Exception:
                        continue

            if used_edit is not None:
                print(f"[drv][{self._ts()}] open_char_file: path filled, confirming ENTER")
                try:
                    used_edit.type_keys('{ENTER}')
                except Exception:
                    try:
                        send_keys('{ENTER}')
                    except Exception:
                        pass
            else:
                print(f"[drv] warn: file dialog Edit not found; skip typing to avoid beep")
            self._sleep(0.5)
            # 文件加载后控件可能重建，清理缓存句柄以便重新发现
            try:
                self._grid_hwnd_cached = None  # type: ignore[attr-defined]
            except Exception:
                pass
        except Exception:
            # 放弃在对话框里发按键，避免系统提示音
            self._sleep(0.2)

    def fill_sortie(self, value: str) -> None:
        try:
            print(f"[drv][{self._ts()}] fill_sortie: begin value='{value}'")
            frm = self._frame('insert')
            tb = self._textbox_by_index(frm, 0)
            tb.set_edit_text(value)
        except Exception:
            try:
                send_keys(value)
            except Exception:
                pass
        self._sleep(0.1)
        print(f"[drv][{self._ts()}] fill_sortie: end")

    # --- canvas and scrolling ---
    def _get_canvas_rect(self) -> Tuple[int, int, int, int]:
        rect = self.win.rectangle()
        left = rect.left + 100
        top = rect.top + 120
        right = rect.right - 200
        bottom = rect.top + 420
        return left, top, right, bottom

    def _wait_grid_stable(self, timeout: float = 1.0, poll: float = 0.05) -> None:
        try:
            t0 = time.perf_counter()
            print(f"[drv][{self._ts()}] wait_grid_stable: start timeout={timeout:.2f}s")
            deadline = time.time() + max(0.1, float(timeout))
            last = None
            stable = 0
            while time.time() < deadline:
                try:
                    frm = self._frame('info')
                    wr = self._grid(frm, fast=True).wrapper_object()
                    h = int(getattr(wr, 'handle', getattr(wr, 'element_info').handle))
                except Exception:
                    h = None
                if h and h == last:
                    stable += 1
                    if stable >= 3:
                        break
                else:
                    stable = 0
                    last = h
                self._sleep(max(0.02, poll))
        except Exception:
            pass
        finally:
            try:
                elapsed = time.perf_counter() - t0
            except Exception:
                elapsed = 0.0
            print(f"[drv][{self._ts()}] wait_grid_stable: done elapsed={elapsed:.3f}s")

    def _scroll_grid_to_percent(self, grid, percent: float, *, charfile_path: Optional[str] = None) -> None:
        # 聚焦网格后发键盘消息（HOME/RIGHT×N）实现可复现的滚动
        try:
            rect = grid.rectangle(); px = rect.left + 12; py = rect.top + 12
            try:
                if win32gui and hasattr(self.win, 'handle'):
                    win32gui.SetForegroundWindow(self.win.handle)
            except Exception:
                pass
            self.win.click_input(coords=(px, py))
            self._sleep(0.03)
            mouse.click(button='right', coords=(px, py))
            self._sleep(0.02)
        except Exception:
            pass

        if not charfile_path:
            return

        try:
            plan = get_scroll_plan(charfile_path, viewport_cols=self._viewport_cols_default, right_margin=2)
            # 聚焦并点击网格，确保滚动消息送达正确控件
            try:
                grid.set_focus()
            except Exception:
                pass
            try:
                rect = grid.rectangle()
                self.win.click_input(coords=(rect.left + 8, rect.top + 8))
                self._sleep(0.01)
            except Exception:
                pass
            hwnd = int(getattr(grid, 'handle', getattr(grid, 'element_info').handle))
            try:
                cls = win32gui.GetClassName(hwnd) if win32gui else '<no-win32gui>'
            except Exception:
                cls = '<unknown>'
            print(f"[drv][{self._ts()}] grid hwnd={hex(hwnd)} class={cls}")

            # 鐠侊紕鐣?desired / S / P / R
            W = int(self._viewport_cols_default)
            r = 2
            if self.cfg.scroll_to_file_end:
                total = int(plan.get('total', 0))
                desired = max(0, total - 1)
            else:
                desired = int(plan.get('desired', 0))
            desired = max(0, desired)
            S = max(0, desired - W + r)
            try:
                percent = plan.get('percent')
            except Exception:
                percent = None
            print(f"[drv][{self._ts()}] grid-scroll plan: desired={desired} W={W} r={r} steps={S} percent={percent}")

            # 复位到最左侧（HOME）并执行绝对定位（THUMBPOSITION）
            if not win32gui:
                print("[drv] warn: win32gui not available; WM_HSCROLL disabled by config")
                return

            # 复位到最左侧（SB_LEFT 或 HOME）
            try:
                win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_LEFT, 0)
                win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_ENDSCROLL, 0)
            except Exception:
                try:
                    win32gui.SendMessage(hwnd, win32con.WM_KEYDOWN, win32con.VK_HOME, 0)
                    win32gui.SendMessage(hwnd, win32con.WM_KEYUP, win32con.VK_HOME, 0)
                except Exception:
                    pass
            self._sleep(0.012)

            # 可选：绝对定位（部分控件不支持，默认关闭）
            if getattr(self.cfg, 'use_thumb_position', False):
                try:
                    import win32api  # type: ignore
                    pos16 = max(0, min(65535, int(float(plan.get('percent', 0.0)) * 65535)))
                    wparam = win32api.MAKELONG(win32con.SB_THUMBPOSITION, pos16)
                    win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, wparam, 0)
                    win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_ENDSCROLL, 0)
                    print(f"[drv] hscroll: THUMBPOSITION pos16={pos16}")
                except Exception:
                    print("[drv] hscroll: THUMBPOSITION not supported; skipping")

            if self.cfg.fast_page and desired >= W:
                # 使用 S 分解为整页与余数，避免过翻
                P = max(0, S // W)
                R = max(0, S - P * W)
                if getattr(self.cfg, 'page_only', False):
                    R = 0
                try:
                    for i in range(P):
                        win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_PAGERIGHT, 0)
                        self._sleep(0.01)
                    win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_ENDSCROLL, 0)
                    self._sleep(0.01)
                except Exception:
                    pass
                # 余数 R：继续 RIGHT × R
                try:
                    for i in range(R):
                        win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_LINERIGHT, 0)
                        if (i % 10) == 0:
                            self._sleep(0.003)
                    win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_ENDSCROLL, 0)
                except Exception:
                    pass
                print(f"[drv] fast-page: P={P} pages, R={R} rights, S={S}, W={self._viewport_cols_default}")
            else:
                # 从最左开始逐步 RIGHT，直到尾部刚好可见
                steps = S
                if steps > 0:
                    try:
                        for i in range(steps):
                            win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_LINERIGHT, 0)
                            if (i % 10) == 0:
                                self._sleep(0.003)
                        win32gui.SendMessage(hwnd, win32con.WM_HSCROLL, win32con.SB_ENDSCROLL, 0)
                    except Exception:
                        pass
                print(f"[drv] grid-scroll KEY plan: steps={steps} plan={plan}")
        except Exception as e:
            print(f"[drv] grid-scroll KEY plan error: {e}")

    def _click_canvas(self, x: int, y: int) -> None:
        try:
            self.win.click_input(coords=(x, y))
        except Exception:
            pass
        self._sleep(0.05)

    def prepare_scroll_for_tail(self, charfile_path: str) -> None:
        try:
            print(f"[drv][{self._ts()}] prepare_scroll_for_tail: begin")
            self._wait_grid_stable(timeout=getattr(self.cfg, 'grid_wait_timeout_s', 0.8))
            frm = self._frame('info')
            # 滚动使用非 fast 的句柄定位，确保命中实际 viewport
            grid = self._grid(frm).wrapper_object()
            plan = get_scroll_plan(charfile_path, viewport_cols=self._viewport_cols_default, right_margin=2)
            percent = float(plan.get('percent', 1.0) or 1.0)
            self._scroll_grid_to_percent(grid, percent, charfile_path=charfile_path)
        except Exception:
            pass

    def insert_text_at_tail(self, charfile_path: str) -> None:
        try:
            print(f"[drv][{self._ts()}] insert_text_at_tail: begin")
            self._wait_grid_stable(timeout=getattr(self.cfg, 'grid_wait_timeout_s', 0.8))
            frm = self._frame('info')
            # 滚动使用非 fast 的句柄定位，确保命中实际 viewport
            grid = self._grid(frm).wrapper_object()
            plan = get_scroll_plan(charfile_path, viewport_cols=self._viewport_cols_default, right_margin=2)
            percent = float(plan.get('percent', 1.0) or 1.0)
            self._scroll_grid_to_percent(grid, percent, charfile_path=charfile_path)
        except Exception:
            pass

        try:
            metrics = get_metrics_with_cache(charfile_path)
            left, top, right, bottom = self._get_canvas_rect()
            canvas_h = max(1, bottom - top)
            cell_h = canvas_h / 16.0
            anchor_y = int(top + (metrics.top_row + self.cfg.y_offset) * cell_h + 1)

            # 水平：将落点放在“最后内容列”的可视列，列内偏左中（贴近内容一侧）
            try:
                W = int(self._viewport_cols_default)
                r = 2  # 与滚动计划一致
                # 使用滚动计划参数，计算“最后内容列”在当前可视区域中的列索引
                plan = get_scroll_plan(charfile_path, viewport_cols=W, right_margin=r)
                last_idx = max(0, int(plan.get('last_idx', 0)))
                desired = max(0, int(plan.get('desired', last_idx + 1)))
                S = max(0, desired - W + r)
                # 若仅翻页（page_only），实际滚动步数为页步 P*W
                if getattr(self.cfg, 'page_only', False):
                    P_eff = S // W
                    S_eff = P_eff * W
                else:
                    S_eff = S
                screen_col = max(0, min(W - 1, last_idx - S_eff))
                # 允许再向左微偏移若干列（使落点更靠近内容块）
                extra_left = int(getattr(self.cfg, 'tail_click_extra_left_cols', 0) or 0)
                screen_col = max(0, screen_col - max(0, extra_left))
                # 列内偏移比例（0.0 左 ~ 1.0 右）
                inner = float(getattr(self.cfg, 'tail_click_inner_ratio', 0.45) or 0.45)
                inner = max(0.1, min(0.9, inner))
                col_w = max(1.0, (right - left) / float(W))
                gx_calc = int(left + (screen_col + inner) * col_w)
                gx = max(left + 5, min(right - 8, gx_calc))
            except Exception:
                gx = max(left + 5, right - max(8, self.cfg.x_margin_px))

            gy = max(top + 5, min(bottom - 8, anchor_y))
            print(f"[drv][{self._ts()}] canvas click at tail: ({gx},{gy})")
            self.win.click_input(coords=(gx, gy))
        except Exception:
            pass
        self._sleep(0.1)

        try:
            ins_frm = self._frame('insert')
            try:
                self._btn(ins_frm, '插入文字').click_input()
                print(f"[drv][{self._ts()}] insert: clicked '插入文字'")
            except Exception:
                # 遍历同类按钮，仅精确匹配“插入文字”
                try:
                    cands = ins_frm.wrapper_object().descendants(class_name='ThunderRT6CommandButton')
                except Exception:
                    cands = []
                for b in cands:
                    try:
                        txt = ''
                        try:
                            txt = b.window_text()
                        except Exception:
                            pass
                        if str(txt) == '插入文字':
                            b.click_input()
                            print(f"[drv] insert: clicked inferred '{txt}'")
                            break
                    except Exception:
                        continue
        except Exception:
            try:
                send_keys('{ENTER}')
            except Exception:
                pass
        self._sleep(0.2)

    def transmit(self) -> None:
        try:
            print(f"[drv][{self._ts()}] transmit: begin")
            frm = self._frame('info')
            try:
                grid = self._grid(frm).wrapper_object()
                grid.set_focus()
            except Exception:
                pass
            clicked = False
            try:
                btn = self._btn(frm, '传输信息')
                btn.click_input()
                print("[drv] transmit: clicked '传输信息'")
                clicked = True
            except Exception:
                clicked = False
            if not clicked:
                try:
                    wr = frm.wrapper_object()
                    cands = []
                    try:
                        cands = wr.descendants(class_name='ThunderRT6CommandButton')
                    except Exception:
                        cands = []
                    for b in cands:
                        try:
                            txt = ''
                            try:
                                txt = b.window_text()
                            except Exception:
                                pass
                            if str(txt) == '传输信息':
                                b.click_input(); clicked = True
                                print(f"[drv] transmit: clicked inferred button '{txt}'")
                                break
                        except Exception:
                            continue
                except Exception:
                    pass
            if not clicked and win32gui and getattr(self.win, 'handle', None):
                try:
                    found = []
                    def _cb(h, lp):
                        try:
                            if win32gui.GetClassName(h) == 'ThunderRT6CommandButton':
                                found.append(h)
                        except Exception:
                            pass
                        return True
                    win32gui.EnumChildWindows(self.win.handle, _cb, None)
                    for h in found:
                        try:
                            txt = ''
                            try:
                                txt = win32gui.GetWindowText(h)
                            except Exception:
                                pass
                            if str(txt) == '传输信息':
                                self.app.window(handle=h).click_input(); clicked = True
                                print(f"[drv] transmit: clicked deep-inferred button '{txt}'")
                                break
                        except Exception:
                            continue
                except Exception:
                    pass
            if not clicked:
                try:
                    print("[drv] transmit: fallback Alt+F,X or ENTER")
                    send_keys('%FX')
                except Exception:
                    try:
                        send_keys('{ENTER}')
                    except Exception:
                        pass
        except Exception as e:
            print(f"[drv] transmit error: {e}")
        self._sleep(0.15)

    def wait_monitor_updated(self, timeout: float) -> bool:
        baseline = None
        text_ctrl = None
        try:
            frm = self._frame('info')
            text_ctrl = frm.child_window(class_name='ThunderRT6TextBox', found_index=0)
            baseline = text_ctrl.window_text()
        except Exception:
            try:
                text_ctrl = self.win.child_window(control_type="Text")
                baseline = text_ctrl.window_text()
            except Exception:
                baseline = self.win.window_text()

        start = time.time()
        while time.time() - start < timeout:
            self._sleep(0.3)
            try:
                now = text_ctrl.window_text()
            except Exception:
                now = self.win.window_text()
            if now != baseline:
                print("[drv] monitor updated")
                return True
        print("[drv] monitor wait timeout")
        return False

    def run_once(self, charfile: str, sortie: str) -> bool:
        self.ensure_app()
        self.open_char_file(charfile)
        self.fill_sortie(sortie)
        self.insert_text_at_tail(charfile)
        self.transmit()
        return self.wait_monitor_updated(self.cfg.monitor_timeout_s)

    # --- helpers ---
    def set_date(self, ymd: str) -> None:
        frm = self._frame('realtime')
        try:
            self._textbox_by_index(frm, 0).set_edit_text(ymd)
        except Exception:
            # fallback not available; skip
            pass

    def set_time(self, hms: str) -> None:
        frm = self._frame('realtime')
        try:
            self._textbox_by_index(frm, 1).set_edit_text(hms)
        except Exception:
            try:
                self._textbox_by_index(frm, 2).set_edit_text(hms)
            except Exception:
                # fallback not available; skip
                pass

    def set_serial(self, serial: str) -> None:
        frm = self._frame('realtime')
        try:
            self._textbox_by_index(frm, 3).set_edit_text(serial)
        except Exception:
            pass

    def select_height(self, value: str) -> None:
        frm = self._frame('realtime')
        cmb = self._combo_by_index(frm, 0).wrapper_object()
        try:
            cmb.select(value)
        except Exception:
            try:
                send_keys(value)
            except Exception:
                pass

    def fill_matrix(self, toggles: List[Tuple[int, int]]) -> None:
        frm = self._frame('info')
        grid = self._grid(frm).wrapper_object()
        try:
            grid.set_focus(); grid.click_input()
        except Exception:
            pass
        cur = (0, 0)
        for col, row in toggles:
            dx, dy = col - cur[0], row - cur[1]
            if dx > 0:
                send_keys('{RIGHT %d}' % dx)
            elif dx < 0:
                send_keys('{LEFT %d}' % (-dx))
            if dy > 0:
                send_keys('{DOWN %d}' % dy)
            elif dy < 0:
                send_keys('{UP %d}' % (-dy))
            send_keys(' ')
            cur = (col, row)




