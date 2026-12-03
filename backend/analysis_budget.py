"""Run 失败的 AI 归因：按次估算的每日预算。

不是精确 token 计费——归因由多次 LLM 调用组成，逐个 token 记账要改 llm 层。
这里用「每次分析按固定成本估算」做上限，目标是**防公网被刷**，不是财务对账。
"""
import threading
from datetime import date

from backend.config import settings


class DailyBudget:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._day = date.today()
        self._spent = 0.0

    def _roll(self) -> None:
        today = date.today()
        if today != self._day:
            self._day = today
            self._spent = 0.0

    def allow(self) -> bool:
        with self._lock:
            self._roll()
            return self._spent + settings.analysis_estimated_cost_yuan <= settings.analysis_daily_budget_yuan

    def charge(self) -> None:
        with self._lock:
            self._roll()
            self._spent += settings.analysis_estimated_cost_yuan

    def remaining(self) -> float:
        with self._lock:
            self._roll()
            return max(0.0, round(settings.analysis_daily_budget_yuan - self._spent, 4))

    def _reset(self) -> None:
        with self._lock:
            self._day = date.today()
            self._spent = 0.0


analysis_budget = DailyBudget()
