"""Common glass interaction timing; mirrored by the native Shell adapter."""
MOTION_MS = dict(feedback=120, selection=180, layout=200, material=160, enter=140, exit=100)


def duration(kind, reduced=False):
    return 0 if reduced else MOTION_MS[kind]


from time import monotonic
from PyQt6.QtCore import QObject, QTimer, Qt, QEasingCurve, QAbstractAnimation, pyqtSignal


class FrameAnimation(QObject):
    """Finite popup tween paced to its display, with no idle frame timer.

    Qt's default unified animation timer ticks at roughly 60 Hz. A short native
    menu transition uses an elapsed-time clock and a precise display-rate timer.
    """
    State = QAbstractAnimation.State
    valueChanged = pyqtSignal(object)

    def __init__(self,parent):
        super().__init__(parent)
        self._duration = 160
        self._start,self._end = 0.,1.
        self._state = self.State.Stopped
        self._curve = QEasingCurve(QEasingCurve.Type.Linear)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)

    def setDuration(self,value):
        self._duration = max(0,int(value))

    def setEasingCurve(self,value):
        self._curve = QEasingCurve(value)

    def setStartValue(self,value):
        self._start = float(value)

    def setEndValue(self,value):
        self._end = float(value)

    def state(self):
        return self._state

    def start(self):
        self.stop()
        screen = self.parent().screen()
        refresh = screen.refreshRate() if screen else 60.
        hz = min(180.,max(60.,refresh))
        self._period = 1/hz
        self._began = monotonic()
        self._deadline = self._began
        self._state = self.State.Running
        self._tick()

    def stop(self):
        self.timer.stop()
        self._state = self.State.Stopped

    def _tick(self):
        if self._state != self.State.Running:
            return
        t = min(1.,(monotonic()-self._began)*1000/self._duration) if self._duration else 1.
        if t >= 1.:
            self.stop()
        value = self._start+(self._end-self._start)*self._curve.valueForProgress(t)
        self.valueChanged.emit(value)
        if self._state == self.State.Running:
            self._deadline += self._period
            now = monotonic()
            if self._deadline <= now:
                self._deadline = now+self._period
            # Alternate integer delays around the fractional display period;
            # 180 Hz must not be rounded down to a fixed 6 ms / 167 Hz loop.
            self.timer.start(max(1,round((self._deadline-now)*1000)))
