"""The run's clock: animations play while the rest of the script goes on.

A script never really sleeps (it runs on the server); every wait moves a
virtual clock, and the output records a "wait" item each time the clock moves,
which DSL Studio plays back with the real pauses.

The main script and each running animation (`-- after ...`, `-- animate ...`)
are TASKS.  Exactly one task runs at a time.  When a task waits, it is queued
at the time it wakes, and the task due first runs next; tasks due at the same
time take turns in the order they were queued.  So an animation's print at
2000 ms comes after the main script's print at 1500 ms, exactly as it would
on a real clock, and a variable it changes changes at that moment.

Each animation runs on its own thread, but only to have a stack of its own:
the threads hand over to each other and never run together.  When the main
script ends, the run waits (on the clock) for the animations still playing.
"""

from __future__ import annotations

import heapq
import threading
from fractions import Fraction

MAX_ANIMATIONS = 64             # playing at once
STACK_BYTES = 64 * 1024 * 1024  # an animation's stack: deep enough for the recursion limit


class Aborted(BaseException):
    """The run is over (an error, or terminate): an animation thread unwinds quietly."""


class AnimationFailed(BaseException):
    """An animation stopped with an error: the run reports it (a script's try can't catch it)."""

    def __init__(self, error):
        super().__init__(error)
        self.error = error


class _Task:
    def __init__(self, name):
        self.name = name
        self.go = threading.Event()
        self.thread = None
        self.done = False
        self.waiters = []               # tasks waiting (name.wait()) for this one to end


class Timeline:
    def __init__(self, emit):
        self.emit = emit                # emit({"type": "wait", "ms": ...}) when the clock moves
        self._now = Fraction(0)         # exact, so a wait of 1000/3 shows as 1000/3
        self.queue = []                 # (wake time, order, task)
        self.order = 0
        self.main = _Task("main")
        self.current = self.main
        self.live = []                  # animation tasks not finished yet
        self.error = None
        self.aborted = False

    @property
    def now(self) -> float:
        return float(self._now)

    @property
    def in_animation(self):
        return self.current is not self.main

    def _queue(self, at, task):
        self.order += 1
        heapq.heappush(self.queue, (at, self.order, task))

    def _next(self, me):
        """me is queued (or finished, me None): run the task that is due first."""
        if not self.queue:
            from .errors import DSLLimitError
            raise DSLLimitError("The animations are all waiting for each other to end")
        at, _, task = heapq.heappop(self.queue)
        if at != float("inf") and at > self._now:
            gap = at - self._now
            self.emit({"type": "wait", "ms": int(gap) if gap.denominator == 1 else float(gap)})
            self._now = at
        self.current = task
        if task is me:
            return
        task.go.set()
        if me is None:
            return
        if not me.go.wait(timeout=300):          # a safety net: never hang a server thread
            if me is self.main:
                from .errors import DSLLimitError
                raise DSLLimitError("The animations stopped handing over to each other")
            raise Aborted
        me.go.clear()
        if me is self.main and self.error is not None:
            error, self.error = self.error, None
            raise AnimationFailed(error)
        if self.aborted and me is not self.main:
            raise Aborted

    def wait(self, ms):
        """The running task waits ms milliseconds of clock time."""
        me = self.current
        self._queue(self._now + Fraction(ms), me)
        self._next(me)

    def join(self, task):
        """The running task waits until `task` has ended (the clock goes on)."""
        if task.done:
            return
        me = self.current
        task.waiters.append(me)
        self._next(me)

    def _ended(self, task):
        task.done = True
        for waiter in task.waiters:
            self._queue(self._now, waiter)
        task.waiters = []

    def spawn(self, play):
        """Start an animation now; it runs as soon as the running task waits or ends."""
        self.live = [t for t in self.live if not t.done]
        if len(self.live) >= MAX_ANIMATIONS:
            from .errors import DSLLimitError
            raise DSLLimitError(f"More than {MAX_ANIMATIONS} animations playing at once")
        task = _Task(f"animation {self.order + 1}")

        def body():
            task.go.wait()
            task.go.clear()
            if self.aborted:
                return
            try:
                play()
            except Aborted:
                task.done = True
                return
            except BaseException as exc:            # noqa: BLE001 -- handed to the main script
                task.done = True
                self.error = exc
                self.aborted = True
                self.current = self.main
                self.main.go.set()
                return
            self._ended(task)
            try:
                self._next(None)                     # finished: the next task runs
            except BaseException as exc:            # noqa: BLE001
                self.error = exc
                self.aborted = True
                self.current = self.main
                self.main.go.set()

        old = threading.stack_size()
        threading.stack_size(STACK_BYTES)
        try:
            task.thread = threading.Thread(target=body, name=f"bdai-{task.name}", daemon=True)
        finally:
            threading.stack_size(old)
        self.live.append(task)
        self._queue(self._now, task)
        task.thread.start()
        return task

    def finish(self):
        """The main script is done: let every animation play to its end."""
        if any(not t.done for t in self.live):
            self._queue(float("inf"), self.main)
            self._next(self.main)

    def close(self):
        """The run is over: stop whatever is still waiting, and clean up."""
        self.aborted = True
        for task in self.live:
            task.go.set()
        for task in self.live:
            task.thread.join(timeout=5)
        self.live = []
