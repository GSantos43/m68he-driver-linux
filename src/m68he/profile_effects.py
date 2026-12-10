"""Short paint-only entrance effect; layout geometry remains stable."""
from __future__ import annotations

import math
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtWidgets import QGraphicsEffect


class ProfileRevealEffect(QGraphicsEffect):
    """Paint-only fade-in and vertical translate effect without layout reflow."""

    def __init__(self, parent=None, *, max_offset: float = 16.0) -> None:
        super().__init__(parent)
        self._max_offset = float(max(0.0, max_offset))
        self.opacity = 1.0
        self.offset = 0.0
        self.setEnabled(False)

    def set_progress(self, progress: float) -> None:
        p = max(0.0, min(1.0, float(progress)))
        self.opacity = p
        self.offset = self._max_offset * (1.0 - p)
        self.update()

    def boundingRectFor(self, rect: QRectF) -> QRectF:  # type: ignore[override]
        pad = math.ceil(self._max_offset) + 2
        return rect.adjusted(0.0, -2.0, 0.0, float(pad))

    def draw(self, painter) -> None:  # type: ignore[override]
        if self.opacity <= 0.002:
            return
        if self.sourceIsPixmap():
            painter.save()
            painter.setOpacity(painter.opacity() * self.opacity)
            painter.translate(0.0, self.offset)
            self.drawSource(painter)
            painter.restore()
            return
        offset = QPoint()
        pixmap = self.sourcePixmap(
            Qt.CoordinateSystem.LogicalCoordinates,
            offset,
            QGraphicsEffect.PixmapPadMode.NoPad,
        )
        if pixmap.isNull():
            return
        painter.save()
        painter.setOpacity(painter.opacity() * self.opacity)
        painter.drawPixmap(QPointF(offset.x(), offset.y() + self.offset), pixmap)
        painter.restore()
