"""Fiche d'une ressource : l'original à côté de ce qui le remplace, et les réglages du remplacement."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget

from ..core.base_sounds import drawn_with
from ..core.fair_play import BIGGEST, SMALLEST, condition, watched
from ..core.resource_builder import Fit
from ..core.resources import Resource
from ..core.sounds import Sound
from ..i18n import tr
from .pictures import Shown, SyncView
from .player import SoundPlayer
from .resource_jobs import Look, Rendered, ResourceDraft
from .sound_view import LEFT, RIGHT, SoundPair
from .switch import Row, SwitchActions, SwitchCard
from .theme import set_property
from .widgets import Segments, clear_layout, hint_label, make_button, rule, scroll_area, section_label, set_tip, text_label

FITS = [Fit.AUTO, Fit.FILL, Fit.WHOLE, Fit.STRETCH]
WIDTH = 430
_SAME_SIZE = tr("Agrandir ou réduire cet objet pour qu'il occupe la même place que celui du jeu. Décoché : il garde la taille choisie par son auteur, si elle en est proche.")


def version_name(path: str, note: str, main: str) -> str:
    """« Version UHD · 3840 × 2160 », « Voix anglaise », « Explosion 2 »…"""
    if drawn_with(path):
        return Resource.of(path).title
    if "/voice/en/" in path:
        return tr("Voix anglaise")
    if "/voice/" in path:
        return tr("Voix par défaut")
    folder, _, name = path.rpartition("/")
    where = "" if folder == main.rpartition("/")[0] else f" ({folder.rsplit('/', 1)[-1]})"
    high = tr("Version UHD") if any(mark in path for mark in ("uhd", "4k", "2160")) else name
    return f"{high}{where}" + (f" · {note}" if note else "")


def breakable(path: str) -> str:
    """Permet au chemin d'aller à la ligne après « / » et « _ »."""
    return path.replace("/", "/\u200b").replace("_", "_\u200b")


class ResourceDetails(QFrame):
    fileWanted = Signal()
    addonWanted = Signal()
    dropped = Signal(list)
    fitChosen = Signal(object)  # Fit
    adjustWanted = Signal()
    cutWanted = Signal()
    levelChanged = Signal(bool)
    sizeChanged = Signal(float)  # objet 3D : par rapport à l'original ; 0 : celle de son auteur
    editWanted = Signal()  # découper un son, reprendre une image ou régler la taille d'un objet déjà en place
    versionToggled = Signal(str, bool)
    copyWanted = Signal()  # enregistrer l'original sur le PC
    undoWanted = Signal()
    restoreWanted = Signal()
    shareWanted = Signal()

    def __init__(self, player: SoundPlayer, switches: SwitchActions, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self.setFixedWidth(WIDTH)
        self.setAcceptDrops(True)
        self.resource: Resource | None = None
        self.versions: dict[str, QCheckBox] = {}
        self._filling = False
        self._look: Look | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self._stack = QStackedWidget()
        root.addWidget(self._stack)
        self.empty = hint_label(tr("Choisissez une ressource dans la liste pour la voir, l'écouter et la remplacer."))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setContentsMargins(40, 0, 40, 0)
        self._stack.addWidget(self.empty)
        body = QWidget()
        body.setMaximumWidth(WIDTH - 14)
        column = QVBoxLayout(body)
        column.setContentsMargins(18, 16, 14, 16)
        column.setSpacing(10)
        head = QHBoxLayout()
        self.title = text_label("", "title")
        self.badge = text_label("", "badge", wrap=False)
        head.addWidget(self.title, 1)
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(head)
        self.place = hint_label("")
        column.addWidget(self.place)
        self.views = QStackedWidget()
        self.views.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        pictures = QWidget()
        picture_box = QVBoxLayout(pictures)
        picture_box.setContentsMargins(0, 0, 0, 0)
        picture_box.setSpacing(4)
        names = QHBoxLayout()
        names.addWidget(hint_label(tr("Original"), wrap=False), 1)
        self.new_name = hint_label("", wrap=False)
        names.addWidget(self.new_name, 1)
        picture_box.addLayout(names)
        self.pair = SyncView()
        self.pair.setMinimumSize(0, 0)
        self.pair.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.pair.setFixedHeight(236)
        picture_box.addWidget(self.pair)
        self.sounds = SoundPair(player)
        self.other = hint_label(tr("Ce type de fichier n'a pas d'aperçu. Il sera remplacé tel quel."))
        for view in (pictures, self.sounds, self.other):
            self.views.addWidget(view)
        column.addWidget(self.views)
        self.note = hint_label("")
        column.addWidget(self.note)
        self.error = text_label("", "warning")
        column.addWidget(self.error)
        self.warning = text_label("", "warning")
        column.addWidget(self.warning)
        self.versions_card = SwitchCard(switches)
        column.addWidget(self.versions_card)
        self.rule = hint_label("")  # ce qui sert pendant la partie ne change pas comme on veut
        column.addWidget(self.rule)
        pick = QHBoxLayout()
        pick.setSpacing(8)
        self.pick = make_button(tr("Choisir un fichier"), "accent", tooltip=tr("Prendre un son ou une image de votre PC. Vous pouvez aussi le glisser ici."))
        self.from_addon = make_button(tr("Depuis un addon"), "small", tooltip=tr("Prendre l'image ou le son d'un addon du Workshop"))
        self.pick_solid = make_button(tr("Choisir un objet"), "accent", tooltip=tr("Prendre un modèle 3D dans un addon du Workshop, ou dans un dossier de votre PC"))
        pick.addWidget(self.pick)
        pick.addWidget(self.from_addon)
        pick.addWidget(self.pick_solid)
        pick.addStretch(1)
        column.addLayout(pick)

        self.picture_box = QWidget()
        box = QVBoxLayout(self.picture_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        box.addWidget(section_label(tr("Dans le cadre de l'original")))
        self.fits = Segments([fit.label for fit in FITS], [fit.note for fit in FITS])
        for index in range(len(FITS)):
            self.fits.button(index).setStyleSheet("padding: 6px 11px;")
        fit_row = QHBoxLayout()
        fit_row.addWidget(self.fits)
        fit_row.addStretch(1)
        box.addLayout(fit_row)
        self.as_is = hint_label(tr("Fichier préparé pour cette ressource par l'auteur de l'addon : il est copié tel quel."))
        box.addWidget(self.as_is)
        links = QHBoxLayout()
        links.setSpacing(16)
        self.adjust = make_button(tr("Ajuster le cadrage"), "link", tooltip=tr("Régler la taille et la place de votre image dans le cadre du jeu"))
        self.cut = make_button(tr("Supprimer le fond"), "link", tooltip=tr("Rendre transparent ce qui entoure le sujet de votre image"))
        links.addWidget(self.adjust)
        links.addWidget(self.cut)
        links.addStretch(1)
        box.addLayout(links)
        column.addWidget(self.picture_box)
        self.size_box = QWidget()
        sizes = QHBoxLayout(self.size_box)
        sizes.setContentsMargins(0, 0, 0, 0)
        sizes.setSpacing(10)
        self.same_size = QCheckBox(tr("À la taille de l'original"))
        set_tip(self.same_size, _SAME_SIZE)
        self.percent = QSpinBox()
        self.percent.setRange(round(100 * SMALLEST), round(100 * BIGGEST))
        self.percent.setSingleStep(5)
        self.percent.setSuffix(" %")
        set_tip(self.percent, tr("Taille par rapport à l'original, de 75 à 150 %. Au-delà, elle pourrait donner un avantage sur les autres joueurs."))
        sizes.addWidget(self.same_size)
        sizes.addWidget(self.percent)
        sizes.addStretch(1)
        column.addWidget(self.size_box)
        self._resizing = QTimer(self)
        self._resizing.setSingleShot(True)
        self._resizing.setInterval(250)
        self._resizing.timeout.connect(self._send_size)
        self.level = QCheckBox(tr("Même volume que l'original"))
        set_tip(self.level, tr("Régler votre son au même volume que celui du jeu, pour ne pas être surpris en partie"))
        column.addWidget(self.level)
        self.edit = make_button("", "accent")
        column.addWidget(self.edit, 0, Qt.AlignmentFlag.AlignLeft)
        self.solid_note = hint_label(tr("Seule l'apparence change, et seulement pour vous. L'objet garde sa place, et sa forme d'origine quand on le touche."))
        column.addWidget(self.solid_note)
        self.version_box = QWidget()
        self._versions = QVBoxLayout(self.version_box)
        self._versions.setContentsMargins(0, 0, 0, 0)
        self._versions.setSpacing(5)
        column.addWidget(self.version_box)
        column.addStretch(1)
        column.addWidget(rule())
        foot = QHBoxLayout()
        self.path = hint_label("")
        copy = make_button(tr("Copier"), "link", tooltip=tr("Copier le chemin du fichier dans le jeu"))
        self.copy_original = make_button(tr("Enregistrer l'original"), "link", tooltip=tr(
            "Copier le fichier du jeu sur votre PC : une image en PNG, à sa vraie taille et avec sa transparence, ou un son tel quel"
        ))
        self.copy_original.clicked.connect(self.copyWanted)
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.resource.path if self.resource else ""))
        foot.addWidget(self.path, 1)
        foot.addWidget(copy, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(foot)
        column.addWidget(self.copy_original, 0, Qt.AlignmentFlag.AlignLeft)
        actions = QHBoxLayout()
        self.undo = make_button(tr("Annuler cette modification"), "small", tooltip=tr("Oublier ce fichier : rien n'a encore changé en jeu"))
        self.restore = make_button(tr("Restaurer l'original"), "small", tooltip=tr("Effacer votre modification : le jeu retrouve son fichier d'origine"))
        self.share = make_button(tr("Partager"), "small", tooltip=tr("Partager seulement cette ressource"))
        actions.addWidget(self.undo)
        actions.addWidget(self.restore)
        actions.addWidget(self.share)
        actions.addStretch(1)
        column.addLayout(actions)
        self._stack.addWidget(scroll_area(body))

        self.pick.clicked.connect(self.fileWanted)
        self.from_addon.clicked.connect(self.addonWanted)
        self.pick_solid.clicked.connect(self.addonWanted)
        self.fits.changed.connect(lambda index: None if self._filling else self.fitChosen.emit(FITS[index]))
        self.adjust.clicked.connect(self.adjustWanted)
        self.cut.clicked.connect(self.cutWanted)
        self.level.clicked.connect(self.levelChanged)
        self.same_size.clicked.connect(self._send_size)
        self.percent.valueChanged.connect(lambda _value: None if self._filling else self._resizing.start())
        self.edit.clicked.connect(self.editWanted)
        self.undo.clicked.connect(self.undoWanted)
        self.restore.clicked.connect(self.restoreWanted)
        self.share.clicked.connect(self.shareWanted)

    def _send_size(self) -> None:
        self._resizing.stop()
        self.sizeChanged.emit(self.percent.value() / 100 if self.same_size.isChecked() else 0.0)

    # ------------------------------------------------------------------ contenu

    def clear(self) -> None:
        self.resource = None
        self._stack.setCurrentIndex(0)

    def show_resource(self, resource: Resource, versions: list[Resource]) -> None:
        self.resource, self._look = resource, None
        self._stack.setCurrentIndex(1)
        self.title.setText(resource.title)
        self.place.setText(f"{resource.kind.label} · {resource.place}" if resource.place != resource.kind.label else resource.place)
        self.path.setText(breakable(resource.path))
        self.rule.setText(condition(resource.path))
        self.rule.setVisible(bool(self.rule.text()))
        self.copy_original.setVisible(resource.sound or resource.picture)
        self.views.setCurrentIndex(0 if resource.drawn else 1 if resource.sound else 2)
        self.views.setFixedHeight(260 if resource.drawn else 250 if resource.sound else 40)
        self.pair.set_pair(None, None, (tr("Lecture…"), ""))
        self.sounds.set_sound(LEFT, None, empty=tr("Lecture…"))
        self.sounds.set_sound(RIGHT, None)
        clear_layout(self._versions)
        self.versions = {}
        if versions:
            self._versions.addWidget(section_label(tr("Remplacer aussi")))
            if drawn_with(resource.path):
                self._versions.addWidget(hint_label(tr("Le jeu joue l'un de ces sons au hasard : remplacez-les tous pour ne plus entendre l'original.")))
            for version in versions:
                box = QCheckBox(version_name(version.path, "", resource.path))
                set_tip(box, tr("Remplacer aussi cette version du fichier :\n{0}", version.path))
                box.clicked.connect(lambda on, path=version.path: self.versionToggled.emit(path, on))
                self.versions[version.path] = box
                self._versions.addWidget(box)

    def show_look(self, look: Look) -> None:
        self._look = look
        for path, box in self.versions.items():
            box.setText(version_name(path, look.notes.get(path, ""), look.path))

    def show_state(
        self, draft: ResourceDraft | None, rendered: Rendered | None, *, active: str = "", included: set[str], busy: bool = False,
        rows: list[Row] | None = None, notes: tuple[str, ...] = (), shareable: bool = True,
    ) -> None:
        """``active`` : provenance du remplacement en place. ``included`` : autres versions qui changeront aussi. ``rows`` : vos
        remplacements de cette ressource, activés ou non. ``notes`` : ce qui peut surprendre avec celui qui est en place."""
        resource, look = self.resource, self._look
        if resource is None:
            return
        self._filling = True
        self.versions_card.show_rows(rows or [])
        self.versions_card.setEnabled(not busy)
        tone = "wait" if draft is not None else "on" if active else ""
        self.badge.setText({"wait": tr("● Modification en attente"), "on": tr("● Actif")}.get(tone, ""))
        set_property(self.badge, "tone", tone)
        self.badge.setVisible(bool(tone))
        new = rendered.shown or rendered.sound if rendered is not None and draft is not None else look.current if look and draft is None else None
        name = draft.name if draft is not None else active
        waiting = tr("Préparation…") if draft is not None and rendered is None else ""
        self._show_new(
            look, new, name, waiting, rendered.note if rendered is not None and draft is not None else "",
            rendered.beside if rendered is not None and draft is not None else None,
        )
        issues = [] if draft is None or rendered is None else rendered.issues
        lines = [issue.text for issue in issues if not resource.solid or issue.level != "warn"]
        warnings = [issue.text for issue in issues if issue.level == "warn"] if draft is not None else list(notes)
        self.warning.setText("\n".join(f"⚠  {text}" for text in warnings))
        self.warning.setVisible(resource.solid and bool(warnings))
        self.note.setText("\n".join(([look.note] if look is not None and look.note else []) + lines))
        self.note.setVisible(bool(self.note.text()))
        self.error.setText(rendered.error if rendered is not None and draft is not None else "")
        self.error.setVisible(bool(self.error.text()))
        self.pick.setText(tr("Changer de fichier") if draft is not None or active else tr("Choisir un fichier"))
        self.pick_solid.setText(tr("Changer d'objet") if draft is not None or active else tr("Choisir un objet"))
        for button in (self.pick, self.from_addon):
            button.setVisible(not resource.solid)
        self.pick_solid.setVisible(resource.solid)
        self.solid_note.setVisible(resource.solid)
        picture = resource.picture and draft is not None
        self.picture_box.setVisible(picture)
        if picture:
            ready = draft.fit is Fit.AS_IS
            self.fits.setVisible(not ready)
            self.as_is.setVisible(ready)
            self.adjust.setVisible(draft.fit not in (Fit.AS_IS, Fit.STRETCH))
            self.adjust.setText(tr("Cadrage réglé à la main : modifier") if draft.framing is not None else tr("Ajuster le cadrage"))
            self.cut.setText(tr("Retoucher le détourage") if draft.photo is not None and draft.photo.removed else tr("Supprimer le fond"))
            self.cut.setVisible(not ready)
            if not ready:
                self.fits.select(FITS.index(draft.fit))
        free = not watched(resource.path)  # sinon, son volume ou sa taille sont imposés
        self.level.setVisible(resource.sound and free and draft is not None)
        self.level.setChecked(draft.level if draft is not None else True)
        self.level.setText(tr("Même volume que l'original") if draft is None or not draft.edit.volume else tr("Partir du même volume que l'original"))
        self._show_size(draft, rendered)
        again = resource.sound or draft is None and (resource.picture or resource.solid and free)
        self.edit.setVisible(resource.sound and draft is not None or bool(active) and again)
        self.edit.setText(
            tr("Découper et régler le volume") if resource.sound else tr("Reprendre cette image") if resource.picture else tr("Régler sa taille")
        )
        set_tip(
            self.edit,
            tr("Garder un ou plusieurs morceaux du son, et comparer son volume à celui de l'original") if resource.sound
            else tr("La recadrer ou retoucher son détourage") if resource.picture
            else tr("L'agrandir ou le réduire, en le comparant à l'original")
        )
        self.version_box.setVisible(bool(self.versions) and draft is not None)
        for path, box in self.versions.items():
            box.setChecked(path in included)
        self.undo.setVisible(draft is not None)
        self.restore.setVisible(bool(active) and draft is None)
        self.share.setVisible(bool(active) and draft is None and shareable)
        for button in (self.pick, self.from_addon, self.pick_solid, self.undo, self.restore, self.share, self.edit):
            button.setEnabled(not busy)
        self._filling = False

    def _show_size(self, draft: ResourceDraft | None, rendered: Rendered | None) -> None:
        """Taille de l'objet 3D choisi. Pendant qu'on le prépare, les réglages gardent leur valeur."""
        solid = self.resource is not None and self.resource.solid and draft is not None and not watched(self.resource.path)
        self.size_box.setVisible(solid)
        if not solid or rendered is None:
            return
        stuck = rendered.stuck or (tr("Sa taille est inconnue.") if rendered.error else "")
        self.same_size.setEnabled(not stuck)
        self.same_size.setChecked(bool(rendered.size))
        set_tip(self.same_size, stuck or _SAME_SIZE)
        self.percent.setVisible(bool(rendered.size))
        if not self._resizing.isActive():
            self.percent.setValue(round(rendered.size * 100) or 100)  # recocher la case rend la taille de l'original

    def _show_new(self, look: Look | None, new: Shown | Sound | None, name: str, waiting: str, note: str, beside: Shown | None = None) -> None:
        """``beside`` : l'original, montré à la même échelle que le nouveau."""
        original = beside or (look.original if look is not None else None)
        missing = look.problem if look is not None else tr("Lecture…")
        if self.resource is not None and self.resource.sound:
            if original is not self.sounds.sounds[LEFT] or original is None:
                self.sounds.set_sound(LEFT, original if isinstance(original, Sound) else None, empty=missing)
            if new is not self.sounds.sounds[RIGHT] or new is None:
                self.sounds.set_sound(RIGHT, new if isinstance(new, Sound) else None, note, waiting or tr("Pas de remplacement"), name)
        else:
            self.new_name.setText(name)
            self.pair.set_pair(
                original if isinstance(original, Shown) else None, new if isinstance(new, Shown) else None,
                (missing, waiting or tr("Pas de\nremplacement")),
            )

    # ------------------------------------------------------------------ dépôt d'un fichier

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self.resource is not None and event.mimeData().hasUrls():
            event.acceptProposedAction()
            set_property(self, "drop", "yes")

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802, ANN001
        set_property(self, "drop", "")

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        set_property(self, "drop", "")
        self.dropped.emit([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])


