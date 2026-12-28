"""« Envoyer et recevoir » : partager ses modifications, et appliquer celles des autres."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.environment import normalize_addons_dir
from ..core.overrides import resource_changes
from ..core.replacements import active_replacements
from ..i18n import counted, tr
from .context import AppContext
from .game import GameWatcher
from .navigation import Guide, page_header
from .pack_jobs import installed_packs
from .packs import PackActions
from .replace_widgets import JobBar
from .theme import COLORS, picture_icon, set_icon, signals
from .widgets import Banner, hint_label, make_button, text_label


class _Panel(QFrame):
    """Un sens de l'échange : une icône, une phrase, et ses boutons, chacun avec son explication."""

    def __init__(self, icon: str, title: str, note: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self._icon = icon
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(20, 18, 20, 18)
        self._column.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(12)
        self._mark = QLabel()
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(text_label(title, "title"))
        texts.addWidget(hint_label(note))
        head.addWidget(self._mark, 0, Qt.AlignmentFlag.AlignTop)
        head.addLayout(texts, 1)
        self._column.addLayout(head)
        signals.changed.connect(self._paint)
        self._paint()

    def _paint(self) -> None:
        self._mark.setPixmap(picture_icon(self._icon, COLORS["accent_text"], 30))

    def add(self, button: QPushButton, note: str) -> None:
        button.setMinimumWidth(280)
        pair = QVBoxLayout()
        pair.setSpacing(5)
        pair.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        pair.addWidget(hint_label(note))
        self._column.addLayout(pair)

    def finish(self) -> None:
        self._column.addStretch(1)


class ShareTab(QWidget):
    shareRequested = Signal(object)  # éléments à partager : None pour tous
    collectionWanted = Signal()
    changesWanted = Signal()  # voir « Mes modifications »
    communityWanted = Signal()

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(12)
        top = QHBoxLayout()
        header, _note = page_header(tr("Envoyer et recevoir"), tr("Partagez vos modifications avec vos amis, et appliquez les leurs."))
        top.addLayout(header, 1)
        self.guide = Guide(ctx, "partager", [
            (tr("Vous envoyez"), tr("Cochez ce que vous partagez, puis choisissez un fichier, un code ou le Workshop communautaire.")),
            (tr("Votre ami reçoit"), tr("Il colle le code, ou ouvre le fichier, sur cette même page.")),
            (tr("Il choisit"), tr("Il voit tout avant d'accepter, et peut tout retirer ensuite.")),
        ])
        top.addWidget(self.guide.button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.banner = Banner()
        root.addWidget(self.banner)

        self.btn_export = make_button(tr("Partager mes modifications"), "primary", tooltip=tr("Dans un fichier, par un code, ou dans le Workshop communautaire"))
        self.btn_collect = make_button(tr("Créer une collection"), tooltip=tr("Réunir plusieurs packs, à partager par un fichier, un code ou le Workshop communautaire"))
        self.btn_code = make_button(tr("J'ai un code"), "primary", tooltip=tr("Coller le code qu'un ami vous a envoyé"))
        self.btn_open = make_button(tr("Ouvrir un fichier reçu"), tooltip=tr("Un pack ou une collection enregistrés dans un fichier .shinripack. Vous pouvez aussi le glisser dans cette fenêtre."))
        for button, icon, key in ((self.btn_export, "envoyer", "on_accent"), (self.btn_collect, "modifications", "accent_text"),
                                  (self.btn_code, "code", "on_accent"), (self.btn_open, "dossier", "accent_text")):
            set_icon(button, icon, key)
        send = _Panel("envoyer", tr("Envoyer"), tr("Personnages, sons et images que vous avez remplacés."))
        send.add(self.btn_export, tr("Vous choisissez quoi partager, puis comment : un fichier, un code à coller dans un message, ou le Workshop communautaire."))
        send.add(self.btn_collect, tr("Plusieurs packs réunis en un seul envoi : les vôtres, et ceux que vous avez reçus."))
        send.finish()
        receive = _Panel("recevoir", tr("Recevoir"), tr("Ce qu'un ami vous a envoyé. Vous verrez tout avant de l'appliquer."))
        receive.add(self.btn_code, tr("Un long texte qui commence par SHINRI1, reçu dans un message."))
        receive.add(self.btn_open, tr("Un fichier qui se termine par .shinripack."))
        receive.finish()
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(send, 1)
        row.addWidget(receive, 1)
        root.addLayout(row)

        more = QHBoxLayout()
        more.setSpacing(10)
        self.btn_packs = make_button("", "small", tooltip=tr("Voir les packs que vous avez appliqués, et les retirer si vous voulez"))
        self.btn_community = make_button(tr("Parcourir le Workshop communautaire"), "small", tooltip=tr("Les packs et les collections publiés par les autres joueurs"))
        more.addWidget(self.btn_packs)
        more.addWidget(self.btn_community)
        more.addStretch(1)
        root.addLayout(more)
        root.addStretch(1)
        self.bar = JobBar(ctx)
        root.addWidget(self.bar)
        self.packs = PackActions(ctx, game, self, self.bar)
        self.packs.said.connect(self._on_said)
        self.btn_open.clicked.connect(self.packs.choose_file)
        self.btn_code.clicked.connect(self.packs.enter_code)
        self.btn_collect.clicked.connect(self.collectionWanted)
        self.btn_export.clicked.connect(lambda: self.shareRequested.emit(None))
        self.btn_packs.clicked.connect(self.changesWanted)
        self.btn_community.clicked.connect(self.communityWanted)
        ctx.busyChanged.connect(self._on_busy)
        ctx.replacementsChanged.connect(self.refresh)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        addons = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        self._any = bool(active_replacements(addons) or resource_changes(addons))
        count = len(installed_packs(self.ctx.store.data_dir))
        self.btn_packs.setText(counted(count, "1 pack installé", "{0} packs installés"))
        self.btn_packs.setVisible(bool(count))
        self._on_busy(self.ctx.busy)

    def _on_busy(self, busy: bool) -> None:
        for button in (self.btn_code, self.btn_open, self.btn_collect):
            button.setEnabled(not busy)
        self.btn_export.setEnabled(self._any and not busy)

    def _on_said(self, tone: str, text: str) -> None:
        self.refresh()
        if tone == "ok":
            self.banner.show_message(tone, text, tr("Voir mes modifications"), self.changesWanted.emit, tr("Fermer"), self.banner.hide)
        else:
            self.banner.show_message(tone, text)
