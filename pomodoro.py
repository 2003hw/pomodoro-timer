"""
桌面番茄钟 (Pomodoro Timer)
==============================
基于 tkinter 的桌面番茄工作法计时器。

番茄工作法核心规则：
1. 选择一个待完成的任务
2. 设定 25 分钟的番茄工作时间
3. 专注工作直到计时器响起，记录一个番茄
4. 休息 5 分钟（短休息）
5. 每完成 4 个番茄后，进行一次长休息（15 分钟）

架构说明：
---------
- 使用 Python 内置的 tkinter 库构建 GUI，无需安装第三方依赖
- 计时逻辑运行在后台线程（daemon thread），通过 window.after() 安全地
  在主线程更新 UI，避免 tkinter 的线程安全问题
- 状态管理：通过 is_running / is_work_session / completed_sessions
  三个变量控制整个状态机的运转

状态流转：
---------
  [工作25分钟] --完成--> [短休息5分钟] --完成--> [工作25分钟] ...
                                     |
                          每4个番茄 --+--> [长休息15分钟] --完成--> [工作25分钟]...
"""

import tkinter as tk
from tkinter import messagebox
import time
import threading


class PomodoroTimer:
    """
    番茄钟核心类，封装了计时逻辑与 GUI 界面。

    类常量：
        WORK_MIN          : 默认工作时间（分钟）
        SHORT_BREAK_MIN   : 默认短休息时间（分钟）
        LONG_BREAK_MIN    : 默认长休息时间（分钟）
        SESSIONS_BEFORE_LONG : 触发长休息所需的番茄数

    实例属性：
        window            : tkinter 主窗口对象
        always_on_top     : 窗口置顶状态（tk.BooleanVar）
        seconds_left      : 当前会话剩余的秒数
        is_running        : 计时器是否正在倒计时
        is_work_session   : 当前会话是否为工作时间（False 表示休息时间）
        completed_sessions: 本轮已完成的番茄数（长休息后不重置，用于判断何时触发长休息）
        timer_thread      : 后台倒计时线程对象
    """

    # ========== 类常量：默认时长（分钟） ==========
    WORK_MIN = 25             # 默认工作时长
    SHORT_BREAK_MIN = 5       # 默认短休息时长
    LONG_BREAK_MIN = 15       # 默认长休息时长
    SESSIONS_BEFORE_LONG = 4  # 每完成 4 个番茄触发一次长休息

    # =====================================================================
    #  初始化 & 入口
    # =====================================================================

    def __init__(self):
        """
        初始化主窗口、状态变量，构建界面并刷新显示。
        执行顺序：创建窗口 → 设置置顶 → 初始化状态 → 构建 UI → 更新显示
        """
        # ---------- 主窗口设置 ----------
        self.window = tk.Tk()
        self.window.title("番茄钟 - Pomodoro Timer")
        self.window.geometry("400x500")           # 固定窗口大小 400×500
        self.window.resizable(False, False)       # 禁止拉伸窗口
        self.window.configure(bg="#faf0e6")       # 暖色背景：杏仁白

        # ---------- 窗口置顶 ----------
        # 默认置顶，用户可通过复选框切换
        self.always_on_top = tk.BooleanVar(value=True)
        self.window.wm_attributes("-topmost", True)

        # ---------- 计时器核心状态 ----------
        self.seconds_left = self.WORK_MIN * 60   # 将分钟转为秒（初始为工作时间）
        self.is_running = False                   # 倒计时是否在进行中
        self.is_work_session = True               # 当前是否处于工作时段
        self.completed_sessions = 0               # 本轮已完成的番茄数
        self.timer_thread = None                  # 后台倒计时线程引用

        # 构建界面 → 刷新初始显示
        self._build_ui()
        self._update_display()

    def run(self):
        """
        启动主事件循环。
        此方法会阻塞当前线程直到窗口被关闭。
        """
        self.window.mainloop()

    # =====================================================================
    #  UI 构建：将所有控件组织到主窗口中
    #  布局层次（从上到下）：
    #     🍅 图标
    #     标题 "番茄钟"
    #     会话类型标签（工作 / 短休息 / 长休息）
    #     Canvas 圆形倒计时（外圈 + 进度弧 + 中心数字）
    #     番茄计数显示
    #     [开始] [暂停] [重置] 按钮
    #     时长设置 Spinbox 行
    #     窗口置顶复选框
    #     底部提示文字
    # =====================================================================

    def _build_ui(self):
        """
        构建完整的用户界面。
        每个控件都使用 .pack() 自上而下排列，按钮使用 Frame 横向排列，
        设置行使用 grid 布局。
        """

        # -------- 🍅 大图标 --------
        self.tomato_label = tk.Label(
            self.window,
            text="🍅",
            font=("Segoe UI Emoji", 48),
            bg="#faf0e6",
        )
        self.tomato_label.pack(pady=(30, 0))

        # -------- 中文标题 --------
        self.title_label = tk.Label(
            self.window,
            text="番茄钟",
            font=("Microsoft YaHei", 20, "bold"),
            fg="#cc3300",        # 深红棕色，呼应番茄主题
            bg="#faf0e6",
        )
        self.title_label.pack(pady=(0, 5))

        # -------- 会话类型标签（动态变化：工作时间 / 短休息 / 长休息） --------
        self.session_label = tk.Label(
            self.window,
            text="🍅 工作时间",
            font=("Microsoft YaHei", 14),
            fg="#e67300",        # 橙色
            bg="#faf0e6",
        )
        self.session_label.pack(pady=(0, 15))

        # -------- Canvas 圆形倒计时区域 --------
        # 用 Canvas 而非 Label 来绘制圆环 + 进度弧，视觉效果更丰富
        self.timer_canvas = tk.Canvas(
            self.window,
            width=260,
            height=260,
            bg="#faf0e6",
            highlightthickness=0,  # 去掉默认边框
        )
        self.timer_canvas.pack()

        # 外圈圆环（静态装饰，始终可见）
        self.circle = self.timer_canvas.create_oval(
            10, 10, 250, 250,
            outline="#cc3300",
            width=6,
            fill="#fff5ee",       # 淡米色填充
        )

        # 中心时间文字（动态更新）
        self.timer_text = self.timer_canvas.create_text(
            130, 130,
            text="25:00",
            font=("Consolas", 42, "bold"),  # 等宽字体保证数字不跳动
            fill="#cc3300",
        )

        # 进度弧线（顺时针从顶部开始，随时间减少而缩短）
        # start=90 表示从 12 点钟方向开始绘制
        # extent 为负值表示逆时针方向，表示"消耗"的进度
        self.arc = self.timer_canvas.create_arc(
            20, 20, 240, 240,
            start=90,
            extent=0,
            outline="#ff6347",    # 番茄红
            width=4,
            style="arc",          # 仅绘制弧线，不填充扇形
        )

        # -------- 番茄计数标签 --------
        self.count_label = tk.Label(
            self.window,
            text="🍅 × 0",
            font=("Microsoft YaHei", 12),
            fg="#999999",
            bg="#faf0e6",
        )
        self.count_label.pack(pady=(10, 15))

        # -------- 按钮区域（开始 / 暂停 / 重置） --------
        # 使用 Frame 容器横向排列三个按钮
        btn_frame = tk.Frame(self.window, bg="#faf0e6")
        btn_frame.pack()

        # 按钮公共样式：去除默认边框、添加手型光标
        button_style = {
            "font": ("Microsoft YaHei", 12, "bold"),
            "width": 10,
            "height": 1,
            "border": 0,
            "cursor": "hand2",
        }

        # 开始按钮 — 番茄红
        self.start_btn = tk.Button(
            btn_frame,
            text="▶ 开始",
            command=self.start,
            bg="#ff6347",
            fg="white",
            activebackground="#ff7f50",   # 按下时变亮
            activeforeground="white",
            **button_style,
        )
        self.start_btn.pack(side=tk.LEFT, padx=5)

        # 暂停按钮 — 橙色，初始禁用（计时未开始不能暂停）
        self.pause_btn = tk.Button(
            btn_frame,
            text="⏸ 暂停",
            command=self.pause,
            bg="#ffa500",
            fg="white",
            activebackground="#ffb732",
            activeforeground="white",
            state=tk.DISABLED,
            **button_style,
        )
        self.pause_btn.pack(side=tk.LEFT, padx=5)

        # 重置按钮 — 灰色
        self.reset_btn = tk.Button(
            btn_frame,
            text="↺ 重置",
            command=self.reset,
            bg="#999999",
            fg="white",
            activebackground="#aaaaaa",
            activeforeground="white",
            **button_style,
        )
        self.reset_btn.pack(side=tk.LEFT, padx=5)

        # -------- 时长设置区域 --------
        # 使用 grid 布局排列：工作时长 | 短休息 | 长休息
        settings_frame = tk.Frame(self.window, bg="#faf0e6")
        settings_frame.pack(pady=(20, 10))

        # 工作时长设置
        tk.Label(
            settings_frame,
            text="工作时长:",
            font=("Microsoft YaHei", 10),
            bg="#faf0e6",
            fg="#666666",
        ).grid(row=0, column=0, padx=(0, 3))

        # IntVar 绑定 Spinbox 的值，修改后通过 command 回调即时反映
        self.work_var = tk.IntVar(value=self.WORK_MIN)
        tk.Spinbox(
            settings_frame,
            from_=1, to=60,               # 范围 1~60 分钟
            textvariable=self.work_var,
            width=4,
            font=("Microsoft YaHei", 10),
            command=self._on_settings_change,  # 值改变时更新计时器
        ).grid(row=0, column=1, padx=(0, 12))

        # 短休息时长设置
        tk.Label(
            settings_frame,
            text="短休息:",
            font=("Microsoft YaHei", 10),
            bg="#faf0e6",
            fg="#666666",
        ).grid(row=0, column=2, padx=(0, 3))

        self.short_var = tk.IntVar(value=self.SHORT_BREAK_MIN)
        tk.Spinbox(
            settings_frame,
            from_=1, to=30,
            textvariable=self.short_var,
            width=4,
            font=("Microsoft YaHei", 10),
            command=self._on_settings_change,
        ).grid(row=0, column=3, padx=(0, 12))

        # 长休息时长设置
        tk.Label(
            settings_frame,
            text="长休息:",
            font=("Microsoft YaHei", 10),
            bg="#faf0e6",
            fg="#666666",
        ).grid(row=0, column=4, padx=(0, 3))

        self.long_var = tk.IntVar(value=self.LONG_BREAK_MIN)
        tk.Spinbox(
            settings_frame,
            from_=1, to=60,
            textvariable=self.long_var,
            width=4,
            font=("Microsoft YaHei", 10),
            command=self._on_settings_change,
        ).grid(row=0, column=5)

        # -------- 窗口置顶复选框 --------
        self.top_check = tk.Checkbutton(
            self.window,
            text="窗口置顶",
            variable=self.always_on_top,
            command=self._toggle_top,      # 勾选/取消时立即生效
            font=("Microsoft YaHei", 10),
            bg="#faf0e6",
            fg="#999999",
            selectcolor="#faf0e6",
            activebackground="#faf0e6",
        )
        self.top_check.pack(pady=(5, 0))

        # -------- 底部提示文字 --------
        tk.Label(
            self.window,
            text="4 个番茄后自动进入长休息",
            font=("Microsoft YaHei", 9),
            fg="#cccccc",
            bg="#faf0e6",
        ).pack(side=tk.BOTTOM, pady=10)

    # =====================================================================
    #  设置相关方法
    # =====================================================================

    def _toggle_top(self):
        """
        切换窗口置顶状态。
        直接从 always_on_top (tk.BooleanVar) 读取当前复选框的值，
        设置 wm_attributes 的 "-topmost" 属性。
        """
        self.window.wm_attributes("-topmost", self.always_on_top.get())

    def _on_settings_change(self):
        """
        用户在 Spinbox 中修改时长后的回调。
        仅在计时器未运行时允许即时更新显示；
        如果计时器正在运行，忽略本次修改（当前会话结束后才生效）。
        """
        if not self.is_running:
            self.seconds_left = self._current_session_seconds()
            self._update_display()

    # =====================================================================
    #  时长计算辅助方法
    # =====================================================================

    def _current_session_seconds(self):
        """
        返回当前会话类型对应的总秒数（用于更新倒计时初始值）。

        逻辑：
        - 如果是工作会话 → 返回用户设置的工作时长（秒）
        - 如果是休息会话：
            - 已完成番茄数是 4 的倍数（且 > 0）→ 长休息时长
            - 否则 → 短休息时长
        """
        if self.is_work_session:
            return self.work_var.get() * 60
        elif self.completed_sessions > 0 and self.completed_sessions % self.SESSIONS_BEFORE_LONG == 0:
            if not self.is_work_session:
                return self.long_var.get() * 60
        return self.short_var.get() * 60

    def _get_break_seconds(self):
        """
        根据已完成番茄数判断本次休息是长休息还是短休息，
        返回对应秒数。

        规则：
            completed_sessions 是 4 的倍数 且 > 0 → 长休息
            其他情况 → 短休息

        注意：此方法假设当前已经是休息时段；判断基于 completed_sessions，
        该值在 _session_finished() 中已有工作完成时先 +1。
        """
        if self.completed_sessions > 0 and self.completed_sessions % self.SESSIONS_BEFORE_LONG == 0:
            return self.long_var.get() * 60
        return self.short_var.get() * 60

    def _current_total_seconds(self):
        """
        返回当前会话的总秒数。
        用于计算进度弧线的百分比（extent）。

        与 _current_session_seconds() 的区别：
        此方法仅在 _update_display 中用于计算进度比例，
        根据 is_work_session 标志直接判断。
        """
        if self.is_work_session:
            return self.work_var.get() * 60
        else:
            return self._get_break_seconds()

    # =====================================================================
    #  界面刷新
    # =====================================================================

    def _update_display(self):
        """
        刷新倒计时数字和进度弧线。

        两个关键计算：
        1. 时间文字：将 seconds_left 转为 "MM:SS" 格式
        2. 进度弧线 extent：
           - progress = 1 - (剩余 / 总时长)，表示已消耗比例
           - extent = -progress * 360，负值表示逆时针绘制
           - 初始 extent=0 表示完整圆环，随着时间流逝弧线变短
        """
        # 时间文字：秒 → 分:秒
        m = self.seconds_left // 60   # 整除得分钟
        s = self.seconds_left % 60    # 取余得秒
        self.timer_canvas.itemconfig(self.timer_text, text=f"{m:02d}:{s:02d}")

        # 进度弧线：根据剩余比例计算弧度
        total = self._current_total_seconds()
        progress = 1 - (self.seconds_left / total) if total > 0 else 0
        # 从上方向(90度)顺时针绘制已消耗的部分
        # extent 为负表示逆时针，正值表示顺时针
        # 这里我们用 -progress*360 使弧线随消耗按顺时针方向缩短
        extent = -int(progress * 360)
        self.timer_canvas.itemconfig(self.arc, extent=extent)

    # =====================================================================
    #  后台倒计时线程（核心计时逻辑）
    # =====================================================================

    def _countdown(self):
        """
        后台倒计时主循环。此方法在独立的 daemon 线程中运行，
        避免阻塞 tkinter 主事件循环导致界面卡死。

        线程安全说明：
            tkinter 不是线程安全的，所有 UI 更新必须通过
            window.after() 调度到主线程执行。

        循环逻辑：
            每 1 秒：
              1. 检查 is_running 标志（主线程可能已暂停/重置）
              2. seconds_left 减 1
              3. 调度主线程刷新显示
            当 seconds_left 降为 0 且计时未停止时：
              调用 _session_finished() 处理会话结束逻辑
        """
        while self.is_running and self.seconds_left > 0:
            time.sleep(1)                 # 等待 1 秒
            if not self.is_running:       # 可能在 sleep 期间被暂停
                break
            self.seconds_left -= 1
            # window.after(0, fn) 将 fn 放入 tkinter 事件队列
            # 由主线程在下一次事件循环中执行，保证线程安全
            self.window.after(0, self._update_display)

        # 倒计时归零且计时器仍在运行 → 触发会话结束
        if self.is_running and self.seconds_left == 0:
            self.window.after(0, self._session_finished)

    # =====================================================================
    #  会话结束处理（状态切换的核心）
    # =====================================================================

    def _session_finished(self):
        """
        当前会话（工作或休息）倒计时结束时调用。

        状态切换逻辑（这是番茄钟状态机的核心）：

        情况 A — 刚刚结束的是【工作】会话：
            1. completed_sessions += 1（完成了一个番茄）
            2. 切换到休息模式 (is_work_session = False)
            3. 根据番茄数决定休息时长：
               - 4 的倍数 → 长休息
               - 其他 → 短休息
            4. 更新会话标签和提醒消息

        情况 B — 刚刚结束的是【休息】会话：
            1. 切换到工作模式 (is_work_session = True)
            2. 设置倒计时为工作时长
            3. 根据番茄数决定消息文案（新一轮 / 下一个）
            4. 注意：completed_sessions 不变（休息不增加番茄计数）

        公共收尾：
            - 刷新显示 → 设置按钮状态 → 弹出提醒对话框 → 系统响铃
        """
        # 停止计时
        self.is_running = False

        # 系统响铃 + 窗口获取焦点
        self.window.bell()
        self.window.focus_force()

        # ------- 分支判断：工作结束 vs 休息结束 -------
        if self.is_work_session:
            # ===== 工作会话结束 → 进入休息 =====
            self.completed_sessions += 1
            self.count_label.config(text=f"🍅 × {self.completed_sessions}")
            self.is_work_session = False
            self.seconds_left = self._get_break_seconds()

            # 根据完成的番茄数判断休息类型
            if self.completed_sessions % self.SESSIONS_BEFORE_LONG == 0:
                # 刚好是第 4/8/12... 个番茄 → 长休息
                self.session_label.config(text="☕ 长休息时间")
                msg = f"🎉 已完成 {self.SESSIONS_BEFORE_LONG} 个番茄！\n该来个长休息了～"
            else:
                # 其他情况 → 短休息
                self.session_label.config(text="☕ 短休息时间")
                msg = f"🍅 第 {self.completed_sessions} 个番茄完成！\n休息一下吧～"
        else:
            # ===== 休息会话结束 → 进入工作 =====
            self.is_work_session = True
            self.seconds_left = self.work_var.get() * 60
            self.session_label.config(text="🍅 工作时间")

            # 根据当前完成情况选择提示语
            if self.completed_sessions % self.SESSIONS_BEFORE_LONG == 0 and self.completed_sessions > 0:
                # 刚结束长休息 → 新一轮开始
                msg = "休息结束！开始新一轮番茄吧～"
            else:
                msg = "休息结束！开始下一个番茄吧～"

        # ------- 公共收尾 -------
        self._update_display()
        self._set_buttons_state(True, False, True)  # 恢复：开始可用，暂停不可用

        # 弹窗提醒（模态对话框，点击确定后关闭）
        messagebox.showinfo("番茄钟提醒", msg)

        # 再响一声（用户关闭对话框后）
        self.window.bell()

    # =====================================================================
    #  按钮事件处理（由 UI 线程调用）
    # =====================================================================

    def start(self):
        """
        开始按钮回调。
        设置 is_running = True 后启动后台倒计时线程。
        线程设为 daemon=True，主窗口关闭时自动销毁。
        """
        self.is_running = True
        self._set_buttons_state(False, True, True)  # 开始禁用，暂停可用
        self.timer_thread = threading.Thread(target=self._countdown, daemon=True)
        self.timer_thread.start()

    def pause(self):
        """
        暂停按钮回调。
        简单地将 is_running 设为 False，后台线程检测到此标志后
        会退出 while 循环，停止倒计时。
        再次点击"开始"会从当前剩余秒数继续。
        """
        self.is_running = False
        self._set_buttons_state(True, False, True)  # 暂停禁用，开始可用

    def reset(self):
        """
        重置按钮回调。
        将所有状态恢复到初始值：
        - 停止计时
        - 切换回工作模式
        - 秒数重置为工作时长
        - 番茄计数清零
        - 刷新 UI
        """
        self.is_running = False
        self.is_work_session = True
        self.seconds_left = self.work_var.get() * 60
        self.completed_sessions = 0
        self.session_label.config(text="🍅 工作时间")
        self.count_label.config(text="🍅 × 0")
        self._update_display()
        self._set_buttons_state(True, False, True)

    def _set_buttons_state(self, start_enabled, pause_enabled, reset_enabled):
        """
        统一设置三个按钮的启用/禁用状态。

        参数：
            start_enabled : 开始按钮是否可用
            pause_enabled : 暂停按钮是否可用
            reset_enabled : 重置按钮是否可用

        典型状态组合：
            未运行时 ：开始✓  暂停✗  重置✓
            运行中   ：开始✗  暂停✓  重置✓
        """
        self.start_btn.config(state=tk.NORMAL if start_enabled else tk.DISABLED)
        self.pause_btn.config(state=tk.NORMAL if pause_enabled else tk.DISABLED)
        self.reset_btn.config(state=tk.NORMAL if reset_enabled else tk.DISABLED)


# =====================================================================
#  程序入口
# =====================================================================
if __name__ == "__main__":
    app = PomodoroTimer()
    app.run()
