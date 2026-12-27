"""Exceptions du logiciel.

Chaque exception porte un message destiné à l'utilisateur (en français), un conseil
optionnel (``hint``) et un détail technique optionnel (``detail``) réservé au journal.
"""

from __future__ import annotations

from ..i18n import tr


class SamError(Exception):
    """Erreur « attendue » : son message peut être affiché tel quel à l'utilisateur."""

    def __init__(self, message: str, *, hint: str | None = None, detail: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.detail = detail

    def full_message(self) -> str:
        return self.message if not self.hint else f"{self.message}\n{self.hint}"


class InvalidWorkshopId(SamError):
    """Texte saisi qui n'est ni un ID Workshop ni une URL Workshop valide."""


class ConfigError(SamError):
    """Chemin manquant ou invalide dans les paramètres (gmad.exe, addons, Workshop…)."""


class AddonNotFound(SamError):
    """L'addon n'est pas présent sur le disque (abonnement ou téléchargement manquant)."""


class UnsupportedFormat(SamError):
    """Le dossier Workshop ne contient aucun format reconnu (GMA, Legacy BIN, dossier extrait)."""


class InvalidGmaError(SamError):
    """Le fichier n'est pas un GMA valide (signature absente, tronqué, structure incohérente)."""


class DecompressionError(SamError):
    """Échec de la décompression d'un fichier Legacy (LZMA)."""


class ExtractionError(SamError):
    """Échec de l'extraction avec gmad.exe."""


class VerificationError(SamError):
    """Les fichiers extraits ne correspondent pas au contenu annoncé par le GMA."""


class UnsafePathError(SamError):
    """Chemin dangereux (sortie du dossier d'extraction, nom réservé Windows, etc.)."""


class InsufficientDiskSpace(SamError):
    """Espace disque insuffisant."""


class InstallError(SamError):
    """Échec de l'installation dans le dossier addons de Shinri Trial."""


class UninstallError(SamError):
    """Échec (total ou partiel) d'une désinstallation."""


class NetworkError(SamError):
    """Page web illisible : pas de connexion, délai dépassé, ou refus du site (``status`` = code HTTP)."""

    def __init__(self, message: str, *, status: int | None = None, detail: str | None = None):
        super().__init__(message, detail=detail)
        self.status = status


class OperationCancelled(SamError):
    """L'utilisateur a annulé l'opération."""

    def __init__(self, message: str = tr("Opération annulée.")):
        super().__init__(message)
