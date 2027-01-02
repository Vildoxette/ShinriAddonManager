"""« Workshop communautaire » : chercher, consulter, installer et publier des packs."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Callable

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QMouseEvent, QShowEvent
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from ..core.community import CATEGORIES, REASONS, Card, Collection, Page, Sheet, author_key, category, save_key
from ..core.errors import SamError
from ..core.packs import DOWNLOADS
from ..core.resources import Kind
from ..core.vault import forget_admin, save_admin, saved_admin
from ..i18n import tr
from .admin import AdminDialog, AdminKeyDialog
from .community_api import (
    CommunityApi, Download, OpenedSheet, Place, Search, count_job, covers_job, download_job, mine_job, place_job, publish_job, remembered,
    report_job, search_job, sheet_job, withdraw_job,
)
from .context import AppContext
from .game import GameWatcher
from .links import open_workshop_pages
from .navigation import Guide, page_header
from .pack_dialogs import CollectionDialog, ExportDialog, Heading
from .pack_jobs import Parcel, Received, cover, encoded, installed_packs
from .packs import PackActions
from .replace_widgets import JobBar
from .resource_list import icon_of
from .theme import COLORS, picture_icon, search_icon, set_property
from .widgets import (
    Banner, FlowLayout, Segments, Thumb, clear_layout, format_date, hint_label, make_button, megabytes, scroll_area, section_label, set_tip,
    text_label,
)
from .workers import LatestTask, start_background

log = logging.getLogger("sam.gui")

COVER = (272, 153)


def times(count: int) -> str:
    return tr("nouveau") if not count else tr("{0} installation{1}", count, 's' if count > 1 else '')


def _icon_of(card: Card) -> str:
    kind = card.kinds[0] if card.kinds else ""
    known = {"modele": "personnages", "sprites": "proces", "interruption": "proces"} | {k.value: icon_of(k) for k in Kind}
    return "tout" if card.collection else known.get(kind, "autres")


def _lines(label: QLabel, count: int) -> QLabel:
    """Réserve la place de ``count`` lignes, et coupe le texte au-delà : les cartes gardent toutes la même hauteur."""
    label.ensurePolished()
    metrics, width = label.fontMetrics(), COVER[0]
    text = label.text()
    area, flags = QRect(0, 0, width, 10_000), Qt.TextFlag.TextWordWrap
    whole, room = text, (count + 0.5) * metrics.lineSpacing()
    while metrics.boundingRect(area, flags, text).height() > room and len(whole) > 4:
        whole = whole[:-4].rstrip(" ,·")
        text = whole + "…"
    label.setText(text)
    label.setFixedHeight(count * metrics.lineSpacing() + 4)
    label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    return label


_SHEET_TIPS = {
    "ajouter": tr("Mettre ce pack de côté, pour le réunir avec d'autres dans une collection"),
    "modifier": tr("Changer le titre, la description, les images ou le contenu de votre publication"),
    "retirer": tr("Supprimer votre publication. Ceux qui l'ont déjà installée la gardent."),
    "signaler": tr("Prévenir la personne qui gère le Workshop communautaire si ce pack pose problème"),
}


class PackCard(QFrame):
    clicked = Signal(str)

    def __init__(self, card: Card, installed: int, parent: QWidget | None = None) -> None:
        """``installed`` : version en place sur ce PC, 0 si le pack n'y est pas."""
        super().__init__(parent)
        self.card = card
        self.setProperty("role", "card")
        self.setFixedWidth(COVER[0] + 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(tr("{0}, par {1}", card.title, card.author))
        column = QVBoxLayout(self)
        column.setContentsMargins(11, 11, 11, 12)
        column.setSpacing(4)
        self.cover = Thumb(*COVER)
        if not card.previews:  # un pack de sons, par exemple : l'icône de sa catégorie
            self.cover.setPixmap(picture_icon(_icon_of(card), COLORS["dim"], 52))
        column.addWidget(self.cover)
        column.addSpacing(3)
        column.addWidget(_lines(text_label(card.title, "headline"), 2))
        column.addWidget(hint_label(tr("Par {0} · {1}", card.author, times(card.downloads))))
        column.addWidget(_lines(hint_label(card.contents), 2))
        states = {"masque": tr("Masqué après des signalements"), "attente": tr("En attente de validation")}
        text = states.get(card.state, "") or ("" if not installed else tr("● Mise à jour disponible") if installed < card.version else tr("● Installé"))
        self.badge = text_label(text, "badge")
        set_property(self.badge, "tone", "on" if text == tr("● Installé") else "wait")
        self.badge.setVisible(bool(text))
        column.addWidget(self.badge)
        column.addStretch(1)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.card.id)

    def keyPressEvent(self, event) -> None:  # noqa: N802, ANN001
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.clicked.emit(self.card.id)
        else:
            super().keyPressEvent(event)


class SheetDialog(QDialog):
    """Fiche d'un pack. ``choice`` : ce que le joueur a demandé (« installer », « signaler », « modifier », « retirer »)."""

    def __init__(self, opened: OpenedSheet, installed: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.choice = ""
        self.wanted = ""  # pack de la collection dont il veut voir la fiche
        sheet, card = opened.sheet, opened.sheet.card
        self.setWindowTitle(card.title)
        self.resize(880, 700)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(26, 22, 26, 12)
        column.setSpacing(10)
        self.cover = Thumb(820, 300, tr("Pas d'aperçu"))
        self._images = opened.images
        if opened.images:
            self.cover.show_image(opened.images[0])
            column.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignHCenter)
        if len(opened.images) > 1:
            strip = QHBoxLayout()
            strip.setSpacing(8)
            for number, image in enumerate(opened.images):
                small = make_button("", "flat", tooltip=tr("Aperçu {0}", number + 1))
                thumb = Thumb(96, 60)
                thumb.show_image(image)
                small.setIcon(thumb.pixmap())
                small.setIconSize(thumb.size())
                small.clicked.connect(lambda _on=False, image=image: self.cover.show_image(image))
                strip.addWidget(small)
            strip.addStretch(1)
            column.addLayout(strip)
        self.look = make_button(tr("Tout voir avant d'installer"), "accent", tooltip=tr(
            "Télécharger, puis regarder chaque image en grand, avant et après, écouter les sons et tourner autour des personnages en 3D. "
            "Rien n'est installé sans votre accord."
        ))
        self.look.clicked.connect(lambda: self._choose("installer"))
        column.addWidget(text_label(card.title, "page"))
        facts = (
            tr("Par {0}", card.author), tr("mis à jour le {0}", format_date(card.updated_at)), tr("version {0}", card.version),
            "" if card.collection else megabytes(card.size), times(card.downloads),
        )
        column.addWidget(hint_label(" · ".join(fact for fact in facts if fact)))
        column.addWidget(self.look, 0, Qt.AlignmentFlag.AlignLeft)
        if sheet.description:
            text = text_label(sheet.description)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            column.addWidget(text)
        self.members: dict[str, QPushButton] = {}
        if card.collection:
            column.addWidget(section_label(tr("{0} packs dans cette collection", len(sheet.members))))
            if sheet.lost:
                column.addWidget(hint_label(tr("{0} pack{0||s} de cette collection {0|a été retiré|ont été retirés} depuis par {0|son|leur} auteur.", sheet.lost)))
            for one in sheet.members:
                row = QHBoxLayout()
                row.setSpacing(12)
                texts = QVBoxLayout()
                texts.setSpacing(1)
                texts.addWidget(text_label(one.title, "headline"))
                texts.addWidget(hint_label(" · ".join(t for t in (tr("Par {0}", one.author), one.contents) if t)))
                row.addLayout(texts, 1)
                see = make_button(tr("Voir la fiche"), "small", tooltip=tr("Voir ce que contient ce pack, et l'installer"))
                see.clicked.connect(lambda _on=False, wid=one.id: self._see(wid))
                self.members[one.id] = see
                row.addWidget(see)
                column.addLayout(row)
        if sheet.dependencies:
            column.addWidget(section_label(tr("Addons du Workshop nécessaires")))
            for need in sheet.dependencies[:12]:
                row = QHBoxLayout()
                row.addWidget(text_label(need.title), 1)
                page = make_button(tr("Page Workshop"), "link", tooltip=tr("Ouvrir la page Steam de cet addon, dans votre navigateur"))
                page.clicked.connect(lambda _on=False, wid=need.id: open_workshop_pages([wid]))
                row.addWidget(page)
                column.addLayout(row)
        groups: dict[str, list[str]] = {}
        for group, title in sheet.items:
            groups.setdefault(group, []).append(title)
        if groups:
            column.addWidget(section_label(tr("Contenu")))
        for group, titles in groups.items():
            shown = ", ".join(titles[:12]) + (tr(" et {0} autre{0||s}", len(titles) - 12) if len(titles) > 12 else "")
            column.addWidget(text_label(group, "headline"))
            column.addWidget(hint_label(shown))
        column.addStretch(1)
        root.addWidget(scroll_area(body), 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(26, 10, 26, 18)
        foot.setSpacing(10)
        self.buttons = {}
        actions = [("ajouter", tr("Ajouter à une collection"), None)] if not card.collection else []
        if sheet.mine:
            change = tr("Modifier la collection") if card.collection else tr("Mettre à jour ma publication")
            actions += [("modifier", change, None), ("retirer", tr("Retirer du Workshop"), "danger")]
        else:
            actions += [("signaler", tr("Signaler"), "flat")]
        for name, label, variant in actions:
            self.buttons[name] = make_button(label, variant, tooltip=_SHEET_TIPS[name])
            foot.addWidget(self.buttons[name])
        foot.addStretch(1)
        close = make_button(tr("Fermer"), tooltip=tr("Revenir à la liste"))
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        if card.collection:
            label = tr("Tout installer")
        elif installed:
            label = tr("Installer la mise à jour") if installed < card.version else tr("Réinstaller")
        else:
            label = tr("Installer")
        self.buttons["installer"] = make_button(label, "primary", tooltip=tr("Télécharger, puis voir tout ce qui va changer avant de l'appliquer"))
        foot.addWidget(self.buttons["installer"])
        for name, button in self.buttons.items():
            button.clicked.connect(lambda _on=False, name=name: self._choose(name))
        root.addLayout(foot)

    def _choose(self, name: str) -> None:
        self.choice = name
        self.accept()

    def _see(self, pack_id: str) -> None:
        self.choice, self.wanted = "voir", pack_id
        self.accept()


class ReportDialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Signaler un pack"))
        self.setFixedWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(tr("Signaler « {0} »", title), "title"))
        self.reason = QComboBox()
        set_tip(self.reason, tr("Pourquoi ce pack pose problème"))
        for key, label in REASONS.items():
            self.reason.addItem(label, key)
        root.addWidget(self.reason)
        self.note = QPlainTextEdit()
        set_tip(self.note, tr("Quelques mots pour aider à comprendre le problème"))
        self.note.setPlaceholderText(tr("Précisez si vous le souhaitez."))
        self.note.setFixedHeight(90)
        root.addWidget(self.note)
        root.addWidget(hint_label(tr("L'administrateur du Workshop communautaire recevra votre signalement. L'auteur ne saura pas qu'il vient de vous.")))
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien envoyer"))
        send = make_button(tr("Envoyer"), "primary", tooltip=tr("Envoyer ce signalement à la personne qui gère le Workshop communautaire"))
        cancel.clicked.connect(self.reject)
        send.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(send)
        root.addLayout(row)


class KeyDialog(QDialog):
    """Clé d'auteur : la copier pour la mettre à l'abri, ou reprendre celle d'un autre PC."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.setWindowTitle(tr("Ma clé d'auteur"))
        self.setFixedWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(tr("Ma clé d'auteur"), "title"))
        root.addWidget(text_label(
            tr(
                "Cette clé secrète prouve que vos publications sont à vous. Sans elle, vous ne pourrez plus les mettre à jour ni les retirer : "
                "gardez-en une copie, et ne la donnez à personne."
            )
        ))
        self.edit = QLineEdit(author_key(ctx.data_dir))
        set_tip(self.edit, tr("Votre clé d'auteur. Gardez-la secrète : elle permet de modifier vos publications."))
        self.edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.edit.setPlaceholderText(tr("Elle sera créée à votre première publication."))
        root.addWidget(self.edit)
        self.banner = Banner()
        root.addWidget(self.banner)
        row = QHBoxLayout()
        copy = make_button(tr("Copier"), tooltip=tr("Copier votre clé, pour la garder en lieu sûr"))
        keep = make_button(tr("Utiliser cette clé"), tooltip=tr("Retrouver vos publications avec une clé copiée depuis un autre PC"))
        close = make_button(tr("Fermer"), "primary", tooltip=tr("Fermer cette fenêtre"))
        copy.setEnabled(bool(self.edit.text()))
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.edit.text()))
        keep.clicked.connect(self._save)
        close.clicked.connect(self.accept)
        row.addWidget(copy)
        row.addWidget(keep)
        row.addStretch(1)
        row.addWidget(close)
        root.addLayout(row)

    def _save(self) -> None:
        try:
            save_key(self._ctx.data_dir, self.edit.text())
        except (SamError, OSError) as exc:
            self.banner.show_message("err", str(exc))
            return
        self.banner.show_message("ok", tr("Clé enregistrée sur ce PC."))


class CommunityTab(QWidget):
    opened = Signal(bool)  # réponse à « le Workshop communautaire est-il ouvert ? »

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._game = ctx, game
        self.place: Place | None = None
        self.cards: dict[str, PackCard] = {}
        self._page = Page()
        self._number = 0
        self._then: Callable[[], None] | None = None  # à faire dès que le Workshop aura répondu
        self._admin = ("", "")  # (adresse, clé d'administration), une fois reconnue par le serveur
        self._places = LatestTask(ctx, self)
        self._places.done.connect(self._on_place)
        self._searcher = LatestTask(ctx, self, delay=0)
        self._searcher.item.connect(self._on_item)
        self._searcher.failed.connect(self._on_search_failed)
        self._build()
        game.loaded.connect(self._fill_people)
        ctx.settingsChanged.connect(self._forget_place)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(12)
        top = QHBoxLayout()
        header, _note = page_header(tr("Workshop communautaire"), tr("Les packs et les collections partagés par les joueurs de Shinri Trial."))
        top.addLayout(header, 1)
        self.btn_key = make_button(tr("Ma clé d'auteur"), "flat", tooltip=tr("Ce qui prouve que vos publications sont à vous. À copier si vous changez de PC."))
        self.btn_collect = make_button(tr("Créer une collection"), tooltip=tr("Réunir plusieurs packs du Workshop communautaire en une seule publication"))
        self.btn_publish = make_button(tr("Publier"), "accent", tooltip=tr("Publier un pack fait avec vos modifications, pour tous les joueurs"))
        self.guide = Guide(self.ctx, "communaute", [
            (tr("Parcourez"), tr("Filtrez par catégorie ou par personnage, puis cliquez sur un pack pour voir ce qu'il contient.")),
            (tr("Installez"), tr("Vous verrez tout ce qui va changer avant de l'accepter, et pourrez le retirer ensuite.")),
            (tr("Publiez"), tr("Partagez vos propres modifications avec tous les joueurs, si vous en avez le droit.")),
        ])
        self.btn_admin = make_button(tr("Administration"), "flat", tooltip=tr("Voir les signalements, masquer, remettre ou supprimer un pack"))
        self.btn_admin.hide()  # seulement pour la personne qui a donné sa clé
        for button in (self.guide.button, self.btn_admin, self.btn_key, self.btn_collect, self.btn_publish):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.banner = Banner()
        root.addWidget(self.banner)
        self.bar = JobBar(self.ctx)
        root.addWidget(self.bar)
        self.views = QStackedWidget()
        closed = QWidget()
        column = QVBoxLayout(closed)
        column.addStretch(1)
        self.closed_text = text_label("", "title")
        self.closed_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.closed_text)
        hint = hint_label(tr("En attendant, vous pouvez échanger des packs entre amis depuis « Envoyer et recevoir »."))
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(hint)
        self.retry = make_button(tr("Réessayer"), tooltip=tr("Essayer à nouveau de joindre le Workshop communautaire"))
        column.addWidget(self.retry, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addStretch(2)
        self.views.addWidget(closed)
        browse = QWidget()
        body = QVBoxLayout(browse)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.search = QLineEdit()
        set_tip(self.search, tr("Tapez une partie du titre d'un pack ou du nom de son auteur"))
        self.search.setPlaceholderText(tr("Chercher un pack, un auteur…"))
        self.search.setClearButtonEnabled(True)
        search_icon(self.search)
        self.kind = QComboBox()
        set_tip(self.kind, tr("Ne montrer qu'une sorte de pack"))
        self.kind.addItem(tr("Toutes catégories"), "")
        self.kind.addItem(tr("Collections seulement"), "collection")
        self.kind.insertSeparator(2)
        for key in CATEGORIES:
            self.kind.addItem(category(key), key)
        self.person = QComboBox()
        set_tip(self.person, tr("Ne montrer que les packs d'un personnage"))
        self.person.addItem(tr("Tous personnages"), "")
        self.person.setMaxVisibleItems(18)
        for box in (self.kind, self.person):  # la recherche garde assez de place, même sur une petite fenêtre
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setFixedWidth(172)
        self.person.view().setMinimumWidth(230)
        self.kind.view().setMinimumWidth(230)
        self.order = Segments([tr("Récents"), tr("Populaires"), tr("Mes publications")], [tr("Les derniers packs publiés d'abord"), tr("Les packs les plus installés d'abord"), tr("Seulement les vôtres : pour les mettre à jour ou les retirer")])
        line.addWidget(self.search, 1)
        line.addWidget(self.kind)
        line.addWidget(self.person)
        line.addWidget(self.order)
        body.addLayout(line)
        self._canvas = QWidget()
        self._flow = FlowLayout(self._canvas, 14)
        self.empty = hint_label("")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(90)
        body.addWidget(self.empty)
        self.again = make_button(tr("Réessayer"), tooltip=tr("Essayer à nouveau de joindre le Workshop communautaire"))
        self.again.hide()
        body.addWidget(self.again, 0, Qt.AlignmentFlag.AlignHCenter)
        body.addWidget(scroll_area(self._canvas), 1)
        pages = QHBoxLayout()
        self.previous = make_button(tr("Page précédente"), "small", tooltip=tr("Revenir aux packs d'avant"))
        self.next = make_button(tr("Page suivante"), "small", tooltip=tr("Voir d'autres packs"))
        pages.addStretch(1)
        pages.addWidget(self.previous)
        pages.addWidget(self.next)
        pages.addStretch(1)
        for button in (self.previous, self.next):  # il faut d'abord savoir s'il y a d'autres pages
            button.hide()
        body.addLayout(pages)
        self.views.addWidget(browse)
        root.addWidget(self.views, 1)
        self.packs = PackActions(self.ctx, self._game, self, self.bar)
        self.packs.said.connect(self.banner.show_message)
        self.packs.changed.connect(self._on_installed)
        self.packs.publishWanted.connect(self.send)
        self.basket: dict[str, tuple[str, str]] = {}  # packs mis de côté pour une collection : numéro → (titre, auteur)

        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(350)
        self._typing.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _t: self._typing.start())
        for combo in (self.kind, self.person):
            combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.order.changed.connect(lambda _i: self.refresh())
        self.previous.clicked.connect(lambda: self._turn(-1))
        self.next.clicked.connect(lambda: self._turn(1))
        for button in (self.retry, self.again):
            button.clicked.connect(self._find_place)
        self.btn_publish.clicked.connect(lambda: self.packs.share(publishing=True))
        self.btn_collect.clicked.connect(lambda: self.collect())
        self.btn_key.clicked.connect(lambda: self._run_dialog(KeyDialog(self.ctx, self)))
        self.btn_admin.clicked.connect(self.administer)
        self.ctx.busyChanged.connect(self._show_place)
        self._show_place()

    def _fill_people(self) -> None:
        catalog = self._game.catalog
        if catalog is None or self.person.count() > 1:
            return
        self.person.blockSignals(True)
        for name, common in sorted({(c.name, c.common_name) for c in catalog.characters}, key=lambda names: names[0].casefold()):
            self.person.addItem(name, common)
        self.person.blockSignals(False)

    # ------------------------------------------------------------------ serveur

    @property
    def api(self) -> CommunityApi | None:
        if self.place is None or not self.place.address:
            return None
        return CommunityApi(self.place.address, author_key(self.ctx.data_dir))

    @property
    def admin_key(self) -> str:
        """Clé d'administration de ce serveur, si elle est connue. Elle n'est jamais envoyée à un autre."""
        address = self.place.address if self.place is not None else ""
        if address and self._admin[0] != address:
            self._admin = address, saved_admin(self.ctx.data_dir, address)
        return self._admin[1] if address else ""

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._fill_people()
        self._game.refresh()
        if self.api is None:
            self._find_place()
        elif not self._page.cards:
            self.refresh()

    def _forget_place(self) -> None:
        self.place = None
        if self.isVisible():
            self._find_place()

    def _find_place(self) -> None:
        self.place = None
        self._show_place()
        settings = self.ctx.settings
        self._places.request(place_job(settings.community_url, settings.community_known))

    def _on_place(self, place: Place) -> None:
        self.place = place
        if place.address and not self.ctx.settings.community_url:
            self.ctx.remember(community_known=place.address)
        self._show_place()
        if place.address:
            self.refresh()
        self.opened.emit(self.api is not None)
        then, self._then = self._then, None
        if then is not None and self.api is not None:
            then()

    def look_up(self) -> None:
        """Cherche si le Workshop communautaire est ouvert, à moins qu'on le sache déjà. Réponse : ``opened``."""
        if self.place is None and not self._places.running:
            self._find_place()

    def _show_place(self) -> None:
        ready = self.api is not None
        self.views.setCurrentIndex(1 if ready else 0)
        self.closed_text.setText(tr("Connexion…") if self.place is None else self.place.message)
        self.retry.setVisible(self.place is not None)
        for button in (self.btn_publish, self.btn_collect):
            button.setEnabled(ready and not self.ctx.busy)
        self.btn_admin.setVisible(bool(self.admin_key))

    # ------------------------------------------------------------------ liste

    def refresh(self) -> None:
        self._number = 0
        self._request()

    def _turn(self, step: int) -> None:
        self._number = max(0, self._number + step)
        self._request()

    def _request(self) -> None:
        api = self.api
        if api is None:
            return
        self._typing.stop()
        order, kind = self.order.current, self.kind.currentData() or ""
        collections = kind == "collection"
        self._searcher.request(search_job(api, Search(
            self.search.text().strip(), "" if collections else kind, self.person.currentData() or "", order == 1, self._number, order == 2,
            "collection" if collections else "",
        )))
        self.again.hide()
        if not self.cards:
            self._say(tr("Recherche des packs…"))

    def _say(self, text: str) -> None:
        self.empty.setText(text)
        self.empty.setVisible(bool(text))

    def _on_item(self, key: str, kind: str, info: dict) -> None:
        if kind == "page":
            self._show_page(info["page"])
        elif kind == "cover" and key in self.cards:
            image: QImage = info["image"]
            self.cards[key].cover.show_image(image if not image.isNull() else None)

    def _show_page(self, page: Page) -> None:
        self._page = page
        clear_layout(self._flow)
        self.cards = {}
        here = self._here()
        for card in page.cards:
            widget = PackCard(card, here.get(card.id, 0))
            widget.clicked.connect(self.open)
            self.cards[card.id] = widget
            self._flow.addWidget(widget)
        mine = self.order.current == 2
        filtered = bool(self.search.text().strip() or self.kind.currentData() or self.person.currentData())
        self._say("" if page.cards else (
            tr("Vous n'avez encore rien publié.") if mine else tr("Aucun pack ne correspond à cette recherche.") if filtered
            else tr("Aucun pack pour le moment. Publiez le premier !")
        ))
        self.previous.setVisible(self._number > 0)
        self.next.setVisible(page.more)

    def _on_search_failed(self, message: str) -> None:
        clear_layout(self._flow)
        self.cards = {}
        self._page = Page()
        self._say(message)
        self.again.show()
        for button in (self.previous, self.next):
            button.hide()

    # ------------------------------------------------------------------ fiche

    def _run_dialog(self, dialog: QDialog) -> bool:
        """Remplacée dans les tests."""
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self.banner.show_message("info" if cancelled else "err", message)

    def open(self, pack_id: str, *, admin: bool = False) -> None:
        """``admin`` : même si ce pack est masqué."""
        api = self.api
        if api is not None and not self.ctx.busy:
            api = replace(api, admin=self.admin_key) if admin else api
            self.banner.hide()
            self.bar.run(sheet_job(api, pack_id), lambda opened: self._show_sheet(opened, api), self._on_failed)

    def show_pack(self, pack_id: str) -> None:
        """Ouvre cette fiche, au besoin dès que le Workshop aura répondu."""
        if self.api is not None:
            self.open(pack_id)
            return
        self._then = lambda: self.open(pack_id)
        self.look_up()

    def on_renewed(self) -> None:
        """Des packs installés viennent d'être mis à jour : leur carte doit le dire."""
        if self.cards:
            self._request()

    def _here(self) -> dict[str, int]:
        """Packs publiés en place sur ce PC : {numéro de fiche: version}."""
        return {p.published: p.version for p in installed_packs(self.ctx.data_dir) if p.published}

    def _show_sheet(self, opened: OpenedSheet, api: CommunityApi) -> None:
        card = opened.sheet.card
        dialog = SheetDialog(opened, self._here().get(card.id, 0), self)
        accepted, choice, wanted = self._run_dialog(dialog), dialog.choice, dialog.wanted
        dialog.deleteLater()
        if accepted:
            {
                "installer": lambda _sheet: self._install(opened, api), "signaler": self._report, "retirer": self._withdraw,
                "ajouter": self._put_aside, "modifier": self.collect if card.collection else self._update,
                "voir": lambda _sheet: self.open(wanted, admin=bool(api.admin)),
            }[choice](opened.sheet)

    def _install(self, opened: OpenedSheet, api: CommunityApi) -> None:
        """Un pack, ou tous ceux d'une collection."""
        sheet = opened.sheet

        def finish(found: list[Download]) -> None:
            received = [Received(d.path, d.sheet.card.title, d.sheet.card.id, d.sheet.card.version, d.error) for d in found]
            if not sheet.card.collection:
                self.packs.open_all(received)
                return
            image = opened.images[0] if opened.images else None
            heading = Heading(sheet.card.title, sheet.card.author, sheet.description, image)
            self.packs.open_all(received, heading, (sheet.card.id, sheet.card.title))

        self.bar.run(download_job(api, sheet, self.ctx.data_dir.joinpath(*DOWNLOADS)), finish, self._on_failed)

    def _on_installed(self, published: list[str]) -> None:
        api = self.api
        if api is not None and published:
            whole = {p.collection for p in installed_packs(self.ctx.data_dir) if p.published in published} - {""}
            start_background(self.ctx, count_job(api, [*published, *whole]), self, lambda _r: None)
        self._request()

    def _report(self, sheet: Sheet) -> None:
        api = self.api
        dialog = ReportDialog(sheet.card.title, self)
        if self._run_dialog(dialog) and api is not None:
            job = report_job(api, sheet.card.id, dialog.reason.currentData(), dialog.note.toPlainText().strip())
            self.bar.run(job, lambda _r: self.banner.show_message("ok", tr("Merci : votre signalement a été envoyé.")), self._on_failed)
        dialog.deleteLater()

    # ------------------------------------------------------------------ administrer

    def administer(self) -> None:
        """Signalements, packs masqués : pour la personne qui gère le Workshop. Sa clé est demandée si on ne la connaît pas."""
        api = self.api
        if api is None:
            if self.place is None:
                self._then = self.administer
                self.look_up()
            return
        key, remember = self.admin_key, False
        if not key:
            asked = AdminKeyDialog(self)
            accepted, key, remember = self._run_dialog(asked), asked.key, asked.remember
            asked.deleteLater()
            if not accepted or not key:
                return
        dialog = AdminDialog(self.ctx, replace(api, admin=key), self)
        dialog.accepted_key.connect(lambda: self._on_admin_key(api.address, key, remember))
        dialog.refused_key.connect(lambda: self._on_admin_key(api.address, "", False))
        accepted = self._run_dialog(dialog)
        wanted, forgotten, again, touched = dialog.wanted, dialog.forgotten, dialog.again_key, dialog.touched
        dialog.deleteLater()
        if again:
            self.administer()
            return
        if forgotten:
            self._on_admin_key(api.address, "", False)
            self.banner.show_message("ok", tr("La clé d'administration est oubliée : ce PC ne la connaît plus."))
        if touched:
            self.refresh()
        if accepted and wanted:
            self.open(wanted, admin=True)

    def _on_admin_key(self, address: str, key: str, remember: bool) -> None:
        """La clé vient d'être reconnue par ce serveur, ou elle ne vaut plus rien (« »)."""
        new, self._admin = (address, key) != self._admin, (address, key)
        self.btn_admin.setVisible(bool(key))
        try:
            if not key:
                forget_admin(self.ctx.data_dir)
            elif remember and new:
                save_admin(self.ctx.data_dir, address, key)
        except OSError as exc:
            log.warning("Clé d'administration non retenue : %s", exc)
            self.banner.show_message("warn", tr("Votre clé n'a pas pu être retenue sur ce PC : il faudra la retaper la prochaine fois."))

    # ------------------------------------------------------------------ publier

    def _update(self, sheet: Sheet) -> None:
        """Nouvelle version d'un pack déjà publié : même fiche."""
        if self.api is not None and not self.ctx.busy:
            self.packs.share(publishing=True, pack=remembered(self.ctx.data_dir, sheet))

    def send(self, dialog: ExportDialog) -> None:
        """Publie ce que la fenêtre de partage a préparé."""
        parcels, collection, covers = dialog.parcels, dialog.collection, dialog.covers
        self._publish(parcels, collection, covers, collection.title if collection is not None else parcels[0].pack.title)

    def _publish(self, parcels: list[Parcel], collection: Collection | None, covers: list[bytes], title: str) -> None:
        api = self.api
        if api is None:
            return

        def clean() -> None:
            for parcel in parcels:
                parcel.file.unlink(missing_ok=True)

        def finish(result: dict) -> None:
            clean()
            if collection is not None:
                self.basket.clear()
            waiting = result.get("state") == "attente"
            what = tr("La collection « {0} »", title) if collection is not None else tr("« {0} »", title)
            self.banner.show_message("ok", tr("{0} est en ligne. ", what) + (
                tr("Elle apparaîtra une fois validée par l'administrateur.") if waiting and collection is not None
                else tr("Il apparaîtra une fois validé par l'administrateur.") if waiting else tr("Tout le monde peut l'installer.")
            ))
            self.order.select(2)
            self.refresh()

        def failed(message: str, cancelled: bool) -> None:
            clean()
            self._on_failed(message, cancelled)
            self.refresh()

        self.bar.run(publish_job(api.address, self.ctx.data_dir, parcels, collection, covers), finish, failed)

    def _put_aside(self, sheet: Sheet) -> None:
        """« Ajouter à une collection » : le pack attend la prochaine collection que le joueur créera ou modifiera."""
        self.basket[sheet.card.id] = sheet.card.title, sheet.card.author
        count = len(self.basket)
        self.banner.show_message(
            "ok", tr(
                "« {0} » est mis de côté ({1} pack{2}). Quand vous avez tout, créez la collection, "
                "ou ouvrez l'une des vôtres pour la modifier.",
                sheet.card.title, count, 's' if count > 1 else '',
            ), tr("Créer une collection"), lambda: self.collect(),
        )

    def collect(self, sheet: Sheet | None = None) -> None:
        """Crée une collection, ou modifie celle-ci."""
        api = self.api
        if api is not None and not self.ctx.busy:
            self.bar.run(mine_job(api), lambda cards: self._compose(cards, sheet), self._on_failed)

    def _compose(self, mine: list[Card], sheet: Sheet | None) -> None:
        aside = [(pack_id, *names) for pack_id, names in self.basket.items()]
        groups = {
            tr("Mis de côté"): aside,
            tr("Dans la collection"): [(c.id, c.title, c.author) for c in sheet.members] if sheet is not None else [],
            tr("Mes publications"): [(c.id, c.title, c.author) for c in mine if not c.collection],
            tr("Packs installés"): [(p.published, p.title, p.author) for p in installed_packs(self.ctx.data_dir) if p.published],
        }
        members = ([c.id for c in sheet.members] if sheet is not None else []) + [pack_id for pack_id, *_names in aside]
        base = Collection(
            sheet.card.title if sheet else "", sheet.card.author if sheet else "", sheet.description if sheet else "", members, sheet.card.id if sheet else "",
        )
        if sum(map(len, groups.values())) < 2:
            self.banner.show_message(
                "info",
                tr(
                    "Il faut au moins deux packs publiés pour faire une collection. Publiez les vôtres, ou ajoutez ceux "
                    "d'autres joueurs depuis leur fiche."
                ),
            )
            return
        dialog = CollectionDialog(self.ctx, groups, base, self)
        accepted, made = self._run_dialog(dialog), dialog.collection
        dialog.deleteLater()
        api = self.api
        if accepted and made is not None and api is not None:
            self.bar.run(covers_job(api, made.members), lambda images: self._send_collection(made, images), self._on_failed)

    def _send_collection(self, collection: Collection, images: list[QImage]) -> None:
        picture = cover(images)
        self._publish([], collection, [encoded(picture)] if picture is not None else [], collection.title)

    def _confirm_withdrawal(self, title: str) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Retirer du Workshop communautaire"))
        box.setText(tr("Retirer « {0} » ?", title))
        box.setInformativeText(tr("La fiche et ses fichiers seront effacés du serveur. Ceux qui ont déjà installé le pack le gardent."))
        yes = box.addButton(tr("Retirer"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def _withdraw(self, sheet: Sheet) -> None:
        api = self.api
        if api is None or not self._confirm_withdrawal(sheet.card.title):
            return

        def finish(_result: object) -> None:
            self.banner.show_message("ok", tr("« {0} » a été retiré du Workshop communautaire.", sheet.card.title))
            self.refresh()

        self.bar.run(withdraw_job(api, sheet.card.id), finish, self._on_failed)
