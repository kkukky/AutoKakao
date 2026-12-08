# -*- coding: utf-8 -*-
"""좌표 붙여넣기 도우미 - 화면 좌표 클릭 -> 문구 붙여넣기 -> 엔터 / 드래그 복사 자동화"""
import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import pyautogui
import pyperclip

VERSION = "1.8.0"

# 단독으로 누를 수 있는 키 (표시 이름 -> pyautogui 키 이름)
KEYS = {"ESC": "esc", "Tab": "tab", "Space": "space", "Backspace": "backspace",
        "Delete": "delete", "F5": "f5", "↑": "up", "↓": "down", "←": "left", "→": "right"}
KEY_CHOICES = list(dict.fromkeys(list(KEYS) + [chr(c) for c in range(65, 91)]
                                 + [str(n) for n in range(10)] + [f"F{n}" for n in range(1, 13)]))
KEY_REV = {v: k for k, v in KEYS.items()}


def build_key_step(ctrl, shift, alt, name):
    """Ctrl/Alt/Shift + 키 조합 단계를 만든다. 알 수 없는 키면 None."""
    name = name.strip()
    if name in KEYS:
        key, disp = KEYS[name], name
    elif len(name) == 1:
        key, disp = name.lower(), name.upper()
    elif name.lower() in pyautogui.KEYBOARD_KEYS:
        key, disp = name.lower(), name.upper()
    else:
        return None
    mods, labels = [], []
    for on, k, lab in ((ctrl, "ctrl", "Ctrl"), (alt, "alt", "Alt"), (shift, "shift", "Shift")):
        if on:
            mods.append(k)
            labels.append(lab)
    return {"type": "key", "label": "+".join(labels + [disp]), "keys": mods + [key]}
APP_NAME = "좌표 붙여넣기 도우미"

# 4K 등 배율이 있는 화면에서도 좌표가 어긋나지 않게 (Tk 생성 전에 호출)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

pyautogui.FAILSAFE = True   # 마우스를 화면 왼쪽 위 모서리로 밀면 즉시 중지
pyautogui.PAUSE = 0.05

BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
SAVE_PATH = os.path.join(BASE, "steps.json")


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP_NAME}  v{VERSION}")
        root.geometry("860x720")
        root.minsize(820, 680)

        self.steps = []
        self.running = False
        self.stop_flag = False
        self.last_copied = ""
        self.pending_drag = None   # (x1, y1, x2, y2)

        self._build()
        self._load()
        self._refresh()

    # ---------------- UI ----------------
    def _build(self):
        pad = {"padx": 10, "pady": 5}

        # ① 위치
        f1 = ttk.LabelFrame(self.root, text="① 클릭할 위치")
        f1.pack(fill="x", **pad)
        r = ttk.Frame(f1); r.pack(fill="x", padx=8, pady=6)
        self.vx, self.vy = tk.StringVar(value="0"), tk.StringVar(value="0")
        ttk.Label(r, text="X").pack(side="left")
        ttk.Entry(r, textvariable=self.vx, width=7).pack(side="left", padx=(2, 10))
        ttk.Label(r, text="Y").pack(side="left")
        ttk.Entry(r, textvariable=self.vy, width=7).pack(side="left", padx=(2, 10))
        ttk.Button(r, text="화면에서 클릭해 지정", command=self.pick_point).pack(side="left", padx=3)
        ttk.Button(r, text="3초 뒤 마우스 위치", command=self.pick_after_delay).pack(side="left", padx=3)
        self.lbl_cap = ttk.Label(r, text="", foreground="#666")
        self.lbl_cap.pack(side="left", padx=8)

        # ① -2 드래그
        f2 = ttk.LabelFrame(self.root, text="①-2 드래그로 복사할 영역")
        f2.pack(fill="x", **pad)
        r = ttk.Frame(f2); r.pack(fill="x", padx=8, pady=6)
        ttk.Button(r, text="드래그 영역 지정 시작", command=self.pick_drag).pack(side="left")
        self.lbl_drag = ttk.Label(r, text="버튼을 누른 뒤 화면에서 직접 드래그하세요")
        self.lbl_drag.pack(side="left", padx=10)
        self.btn_drag_ok = ttk.Button(r, text="확인 · 순서에 추가", command=self.add_drag_step)
        self.btn_drag_re = ttk.Button(r, text="다시 지정", command=self.pick_drag)

        # ② 문구
        f3 = ttk.LabelFrame(self.root, text="② 단계 추가  (클릭·더블클릭은 위 ①에서 지정한 X, Y 위치를 사용합니다)")
        f3.pack(fill="x", **pad)
        nb = ttk.Notebook(f3)
        nb.pack(fill="x", padx=8, pady=6)

        # 탭 1: 입력
        t1 = ttk.Frame(nb, padding=8); nb.add(t1, text="  입력  ")
        ttk.Label(t1, text="클릭 없이 지금 커서가 있는 곳에 문구를 붙여넣습니다.   {복사값} = 드래그 복사한 값",
                  foreground="#666").pack(anchor="w")
        self.txt = tk.Text(t1, height=3, font=("Malgun Gothic", 10))
        self.txt.pack(fill="x", pady=(4, 4))
        r = ttk.Frame(t1); r.pack(fill="x")
        ttk.Button(r, text="＋ 순서에 추가", command=self.add_paste_step).pack(side="right")

        # 탭 2: 엔터
        te = ttk.Frame(nb, padding=8); nb.add(te, text="  엔터  ")
        ttk.Label(te, text="Enter 키를 한 번 누릅니다.", foreground="#666").pack(side="left")
        ttk.Button(te, text="＋ 순서에 추가", command=self.add_enter_step).pack(side="right")

        # 탭 2: 클릭
        t2 = ttk.Frame(nb, padding=8); nb.add(t2, text="  클릭  ")
        ttk.Label(t2, text="①에서 지정한 위치를 한 번 클릭합니다.", foreground="#666").pack(side="left")
        ttk.Button(t2, text="＋ 순서에 추가", command=self.add_click_step).pack(side="right")

        # 탭 3: 더블클릭
        t3 = ttk.Frame(nb, padding=8); nb.add(t3, text="  더블클릭  ")
        ttk.Label(t3, text="①에서 지정한 위치를 두 번 클릭합니다.", foreground="#666").pack(side="left")
        ttk.Button(t3, text="＋ 순서에 추가", command=self.add_dclick_step).pack(side="right")

        # 탭 4: 키
        t4 = ttk.Frame(nb, padding=8); nb.add(t4, text="  키입력  ")
        ttk.Label(t4, text="키보드 키를 누릅니다. (Ctrl 체크 + C = Ctrl+C)", foreground="#666").pack(side="left")
        self.k_ctrl, self.k_alt, self.k_shift = tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar()
        ttk.Checkbutton(t4, text="Ctrl", variable=self.k_ctrl).pack(side="left", padx=(12, 2))
        ttk.Checkbutton(t4, text="Alt", variable=self.k_alt).pack(side="left", padx=2)
        ttk.Checkbutton(t4, text="Shift", variable=self.k_shift).pack(side="left", padx=(2, 6))
        self.v_key = tk.StringVar(value="ESC")
        ttk.Combobox(t4, textvariable=self.v_key, width=10, values=KEY_CHOICES).pack(side="left", padx=4)
        ttk.Button(t4, text="＋ 순서에 추가", command=self.add_key_step).pack(side="right")

        # ③ 순서
        f4 = ttk.LabelFrame(self.root, text="③ 실행 순서")
        f4.pack(fill="both", expand=True, **pad)
        cols = ("no", "kind", "pos", "text", "enter")
        self.tree = ttk.Treeview(f4, columns=cols, show="headings", height=6, selectmode="browse")
        for c, t, w in (("no", "#", 36), ("kind", "종류", 90), ("pos", "좌표", 190), ("text", "문구", 300), ("enter", "엔터", 50)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=8, pady=6)
        self.tree.tag_configure("run", background="#bbf7d0")
        self.tree.bind("<Double-1>", lambda e: self.edit_step())

        r = ttk.Frame(f4); r.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Button(r, text="✎ 수정 (더블클릭)", command=self.edit_step).pack(side="left")
        ttk.Button(r, text="선택 삭제", command=self.del_step).pack(side="left", padx=6)
        ttk.Button(r, text="전체 삭제", command=self.clear_steps).pack(side="left")
        ttk.Button(r, text="▲", width=3, command=lambda: self.move_step(-1)).pack(side="left", padx=(14, 2))
        ttk.Button(r, text="▼", width=3, command=lambda: self.move_step(1)).pack(side="left")

        r = ttk.Frame(f4); r.pack(fill="x", padx=8, pady=(0, 8))
        self.v_rep, self.v_gap, self.v_wait = tk.StringVar(value="1"), tk.StringVar(value="0.5"), tk.StringVar(value="3")
        for label, var, w in (("반복", self.v_rep, 5), ("단계 간격(초)", self.v_gap, 5), ("시작 전 대기(초)", self.v_wait, 5)):
            ttk.Label(r, text=label).pack(side="left", padx=(0, 2))
            ttk.Entry(r, textvariable=var, width=w).pack(side="left", padx=(0, 10))
        self.btn_stop = ttk.Button(r, text="■ 중지", command=self.stop, state="disabled")
        self.btn_stop.pack(side="right")
        self.btn_go = ttk.Button(r, text="▶ 실행", command=self.run)
        self.btn_go.pack(side="right", padx=6)

        # 상태
        self.status = tk.StringVar(value="대기 중  (실행 중 마우스를 화면 왼쪽 위 모서리로 밀면 즉시 중지)")
        bar = ttk.Frame(self.root); bar.pack(fill="x", padx=10, pady=(0, 8))
        ttk.Label(bar, textvariable=self.status, foreground="#444").pack(side="left")
        ttk.Label(bar, text=f"v{VERSION}", foreground="#888").pack(side="right")

    # ---------------- 저장/불러오기 ----------------
    def _load(self):
        try:
            with open(SAVE_PATH, "r", encoding="utf-8") as f:
                self.steps = json.load(f).get("steps", [])
        except Exception:
            self.steps = []

    def _save(self):
        try:
            with open(SAVE_PATH, "w", encoding="utf-8") as f:
                json.dump({"version": VERSION, "steps": self.steps}, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.status.set(f"저장 실패: {e}")

    def _refresh(self, running_idx=None):
        self.tree.delete(*self.tree.get_children())
        for i, s in enumerate(self.steps):
            if s["type"] == "drag":
                vals = (i + 1, "드래그 복사", f'({s["x1"]},{s["y1"]}) → ({s["x2"]},{s["y2"]})', "드래그 후 Ctrl+C", "—")
            elif s["type"] == "click":
                vals = (i + 1, "클릭만", f'({s["x"]},{s["y"]})', "", "—")
            elif s["type"] == "dclick":
                vals = (i + 1, "더블클릭", f'({s["x"]},{s["y"]})', "", "—")
            elif s["type"] == "key":
                vals = (i + 1, "키 입력", "", s["label"], "—")
            elif s["type"] == "enter":
                vals = (i + 1, "엔터만", "", "", "✔")
            else:
                t = s["text"].replace("\n", " ")
                pos = f'({s["x"]},{s["y"]})' if "x" in s else ""
                vals = (i + 1, "클릭·입력" if "x" in s else "입력", pos, t if len(t) < 40 else t[:40] + "…", "✔" if s["enter"] else "—")
            self.tree.insert("", "end", iid=str(i), values=vals, tags=("run",) if i == running_idx else ())

    # ---------------- 좌표 지정 ----------------
    def _overlay(self, on_done, drag):
        """화면 전체를 덮는 반투명 창. drag=False면 클릭 1번, True면 드래그."""
        self.root.withdraw()
        time.sleep(0.25)
        ov = tk.Toplevel()
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        ov.attributes("-alpha", 0.30)
        ov.configure(bg="black", cursor="crosshair")
        sw, sh = ov.winfo_screenwidth(), ov.winfo_screenheight()
        ov.geometry(f"{sw}x{sh}+0+0")
        cv = tk.Canvas(ov, bg="black", highlightthickness=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        msg = "복사할 영역을 드래그하세요  (취소: Esc)" if drag else "클릭할 위치를 클릭하세요  (취소: Esc)"
        cv.create_text(sw // 2, 60, text=msg, fill="white", font=("Malgun Gothic", 22, "bold"))
        st = {"x": 0, "y": 0, "rect": None}

        def finish(result):
            ov.destroy()
            self.root.deiconify()
            if result:
                on_done(*result)

        def down(e):
            st["x"], st["y"] = e.x_root, e.y_root
            if drag:
                st["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#fde047", width=3)

        def move(e):
            if drag and st["rect"]:
                cv.coords(st["rect"], st["x"] - ov.winfo_rootx(), st["y"] - ov.winfo_rooty(), e.x, e.y)

        def up(e):
            if drag:
                if abs(e.x_root - st["x"]) < 3 and abs(e.y_root - st["y"]) < 3:
                    return finish(None)
                finish((st["x"], st["y"], e.x_root, e.y_root))
            else:
                finish((e.x_root, e.y_root))

        cv.bind("<ButtonPress-1>", down)
        cv.bind("<B1-Motion>", move)
        cv.bind("<ButtonRelease-1>", up)
        ov.bind("<Escape>", lambda e: finish(None))
        ov.focus_force()

    def pick_point(self):
        def done(x, y):
            self.vx.set(str(x)); self.vy.set(str(y))
            self.lbl_cap.config(text=f"지정됨: {x}, {y}")
        self._overlay(done, drag=False)

    def pick_after_delay(self):
        n = [3]
        def tick():
            if n[0] > 0:
                self.lbl_cap.config(text=f"마우스를 원하는 위치에 두세요… {n[0]}")
                n[0] -= 1
                self.root.after(1000, tick)
            else:
                x, y = pyautogui.position()
                self.vx.set(str(x)); self.vy.set(str(y))
                self.lbl_cap.config(text=f"지정됨: {x}, {y}")
        tick()

    def pick_drag(self):
        self.btn_drag_ok.pack_forget(); self.btn_drag_re.pack_forget()
        def done(x1, y1, x2, y2):
            self.pending_drag = (x1, y1, x2, y2)
            self.lbl_drag.config(text=f"시작 ({x1}, {y1})  →  끝 ({x2}, {y2})   이 위치가 맞나요?")
            self.btn_drag_ok.pack(side="right"); self.btn_drag_re.pack(side="right", padx=6)
        self._overlay(done, drag=True)

    def add_drag_step(self):
        if not self.pending_drag:
            return
        x1, y1, x2, y2 = self.pending_drag
        self.steps.append({"type": "drag", "x1": x1, "y1": y1, "x2": x2, "y2": y2})
        self.pending_drag = None
        self.btn_drag_ok.pack_forget(); self.btn_drag_re.pack_forget()
        self.lbl_drag.config(text="순서에 추가했습니다")
        self._save(); self._refresh()

    # ---------------- 순서 편집 ----------------
    def add_paste_step(self):
        text = self.txt.get("1.0", "end").rstrip("\n")
        if not text.strip():
            messagebox.showinfo(APP_NAME, "붙여넣을 문구를 입력하세요. (엔터만 필요하면 '엔터' 탭을 쓰세요)")
            return
        self.steps.append({"type": "paste", "text": text, "enter": False})
        self._save(); self._refresh()

    def add_enter_step(self):
        self.steps.append({"type": "enter"})
        self._save(); self._refresh()

    def add_key_step(self):
        step = build_key_step(self.k_ctrl.get(), self.k_shift.get(), self.k_alt.get(), self.v_key.get())
        if not step:
            messagebox.showinfo(APP_NAME, "알 수 없는 키입니다. 목록에서 고르거나 글자 한 개를 입력하세요.")
            return
        self.steps.append(step)
        self._save(); self._refresh()

    def add_dclick_step(self):
        try:
            x, y = int(self.vx.get()), int(self.vy.get())
        except ValueError:
            messagebox.showinfo(APP_NAME, "X, Y는 숫자로 입력하세요.")
            return
        self.steps.append({"type": "dclick", "x": x, "y": y})
        self._save(); self._refresh()

    def add_click_step(self):
        try:
            x, y = int(self.vx.get()), int(self.vy.get())
        except ValueError:
            messagebox.showinfo(APP_NAME, "X, Y는 숫자로 입력하세요.")
            return
        self.steps.append({"type": "click", "x": x, "y": y})
        self._save(); self._refresh()

    def _selected(self):
        s = self.tree.selection()
        return int(s[0]) if s else None

    def del_step(self):
        i = self._selected()
        if i is not None:
            del self.steps[i]
            self._save(); self._refresh()

    def clear_steps(self):
        if not self.steps:
            return
        if messagebox.askyesno(APP_NAME, f"실행 순서 {len(self.steps)}개를 모두 삭제할까요?"):
            self.steps = []
            self._save(); self._refresh()

    def edit_step(self):
        i = self._selected()
        if i is None:
            messagebox.showinfo(APP_NAME, "수정할 단계를 목록에서 선택하세요.")
            return
        s = self.steps[i]
        t = s["type"]
        if t == "enter":
            messagebox.showinfo(APP_NAME, "'엔터만' 단계는 수정할 내용이 없습니다. 삭제 후 다시 추가하세요.")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title(f"{i + 1}번 단계 수정")
        dlg.transient(self.root)
        dlg.grab_set()
        body = ttk.Frame(dlg, padding=12); body.pack(fill="both", expand=True)
        vars_ = {}

        def num_row(parent, label, key):
            v = tk.StringVar(value=str(s[key]))
            vars_[key] = v
            ttk.Label(parent, text=label).pack(side="left")
            ttk.Entry(parent, textvariable=v, width=7).pack(side="left", padx=(2, 10))

        if t in ("click", "dclick") or (t == "paste" and "x" in s):
            row = ttk.Frame(body); row.pack(fill="x", pady=3)
            num_row(row, "X", "x"); num_row(row, "Y", "y")
        if t == "drag":
            row = ttk.Frame(body); row.pack(fill="x", pady=3)
            num_row(row, "시작 X", "x1"); num_row(row, "시작 Y", "y1")
            row = ttk.Frame(body); row.pack(fill="x", pady=3)
            num_row(row, "끝 X", "x2"); num_row(row, "끝 Y", "y2")
        txt = None
        v_enter = tk.BooleanVar(value=s.get("enter", False))
        ks = s.get("keys") or [s.get("key", "esc")]
        v_key = tk.StringVar(value=KEY_REV.get(ks[-1], ks[-1].upper()))
        e_ctrl, e_alt, e_shift = (tk.BooleanVar(value="ctrl" in ks), tk.BooleanVar(value="alt" in ks),
                                  tk.BooleanVar(value="shift" in ks))
        if t == "paste":
            ttk.Label(body, text="붙여넣을 문구").pack(anchor="w", pady=(6, 0))
            txt = tk.Text(body, height=5, width=48, font=("Malgun Gothic", 10))
            txt.pack(fill="x")
            txt.insert("1.0", s["text"])
            ttk.Checkbutton(body, text="붙여넣은 뒤 엔터", variable=v_enter).pack(anchor="w", pady=4)
        if t == "key":
            row = ttk.Frame(body); row.pack(fill="x", pady=3)
            ttk.Checkbutton(row, text="Ctrl", variable=e_ctrl).pack(side="left", padx=2)
            ttk.Checkbutton(row, text="Alt", variable=e_alt).pack(side="left", padx=2)
            ttk.Checkbutton(row, text="Shift", variable=e_shift).pack(side="left", padx=(2, 8))
            ttk.Label(row, text="키").pack(side="left")
            ttk.Combobox(row, textvariable=v_key, width=10, values=KEY_CHOICES).pack(side="left", padx=4)

        def ok():
            try:
                new = dict(s)
                for k, v in vars_.items():
                    new[k] = int(v.get())
                if t == "paste":
                    new["text"] = txt.get("1.0", "end").rstrip("\n")
                    if not new["text"].strip():
                        messagebox.showinfo(APP_NAME, "문구가 비어 있습니다.", parent=dlg)
                        return
                    new["enter"] = v_enter.get()
                if t == "key":
                    ks2 = build_key_step(e_ctrl.get(), e_shift.get(), e_alt.get(), v_key.get())
                    if not ks2:
                        messagebox.showinfo(APP_NAME, "알 수 없는 키입니다.", parent=dlg)
                        return
                    new = ks2
            except ValueError:
                messagebox.showinfo(APP_NAME, "좌표는 숫자로 입력하세요.", parent=dlg)
                return
            self.steps[i] = new
            self._save(); self._refresh()
            self.tree.selection_set(str(i))
            dlg.destroy()

        row = ttk.Frame(body); row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="취소", command=dlg.destroy).pack(side="right")
        ttk.Button(row, text="저장", command=ok).pack(side="right", padx=6)

    def move_step(self, d):
        i = self._selected()
        if i is None or not (0 <= i + d < len(self.steps)):
            return
        self.steps[i], self.steps[i + d] = self.steps[i + d], self.steps[i]
        self._save(); self._refresh()
        self.tree.selection_set(str(i + d))

    # ---------------- 실행 ----------------
    def run(self):
        if self.running:
            return
        if not self.steps:
            messagebox.showinfo(APP_NAME, "실행 순서가 비어 있습니다.")
            return
        try:
            rep = max(1, int(self.v_rep.get()))
            gap = max(0.0, float(self.v_gap.get()))
            wait = max(0.0, float(self.v_wait.get()))
        except ValueError:
            messagebox.showinfo(APP_NAME, "반복·간격·대기 값은 숫자로 입력하세요.")
            return
        self.running, self.stop_flag = True, False
        self.btn_go.config(state="disabled"); self.btn_stop.config(state="normal")
        threading.Thread(target=self._worker, args=(rep, gap, wait), daemon=True).start()

    def stop(self):
        self.stop_flag = True

    def _ui(self, fn):
        self.root.after(0, fn)

    def _sleep(self, sec):
        end = time.time() + sec
        while time.time() < end:
            if self.stop_flag:
                return
            time.sleep(0.05)

    def _worker(self, rep, gap, wait):
        msg = "완료"
        try:
            if wait > 0:
                for left in range(int(wait), 0, -1):
                    self._ui(lambda l=left: self.status.set(f"{l}초 뒤 시작합니다…"))
                    self._sleep(1)
                    if self.stop_flag:
                        break
            for k in range(1, rep + 1):
                for i, s in enumerate(self.steps):
                    if self.stop_flag:
                        break
                    self._ui(lambda i=i, k=k: (self._refresh(i), self.status.set(f"[{k}/{rep}] {i + 1}단계 실행 중…")))
                    self._do(s)
                    self._sleep(gap)
                if self.stop_flag:
                    break
            if self.stop_flag:
                msg = "중지됨"
        except pyautogui.FailSafeException:
            msg = "마우스를 모서리로 밀어 중지됨"
        except Exception as e:
            msg = f"오류: {e}"
        finally:
            self.running = False
            self._ui(lambda: (self._refresh(), self.status.set(msg),
                              self.btn_go.config(state="normal"), self.btn_stop.config(state="disabled")))

    def _do(self, s):
        if s["type"] == "enter":
            pyautogui.press("enter")
            return
        if s["type"] == "key":
            ks = s.get("keys") or [s["key"]]
            if len(ks) > 1:
                pyautogui.hotkey(*ks)
            else:
                pyautogui.press(ks[0])
            return
        if s["type"] == "dclick":
            pyautogui.doubleClick(s["x"], s["y"])
            return
        if s["type"] == "click":
            pyautogui.click(s["x"], s["y"])
            return
        if s["type"] == "drag":
            pyperclip.copy("")
            pyautogui.moveTo(s["x1"], s["y1"])
            pyautogui.dragTo(s["x2"], s["y2"], duration=0.5, button="left")
            time.sleep(0.15)
            pyautogui.hotkey("ctrl", "c")
            time.sleep(0.25)
            self.last_copied = pyperclip.paste()
            return
        text = s["text"].replace("{복사값}", self.last_copied)
        pyperclip.copy(text)
        if "x" in s:   # 예전 버전에서 만든 단계는 클릭 후 붙여넣기
            pyautogui.click(s["x"], s["y"])
        time.sleep(0.2)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.2)
        if s["enter"]:
            pyautogui.press("enter")


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
