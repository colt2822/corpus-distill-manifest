"""Pluggable OCR text normalization hooks."""
from __future__ import annotations

import importlib
import re
from abc import ABC, abstractmethod
from typing import Callable

_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
}


class OCRNormalizer(ABC):
    """Base class for OCR text normalization plugins."""

    @abstractmethod
    def normalize(self, text: str) -> str:
        """Return cleaned text."""


class DefaultOCRNormalizer(OCRNormalizer):
    """Default normalizer: de-hyphenation, ligature expansion, control-char and whitespace cleanup."""

    def normalize(self, text: str) -> str:
        out = text
        for lig, repl in _LIGATURES.items():
            out = out.replace(lig, repl)
        out = re.sub(r"-\s*\n\s*", "", out)
        out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", out)
        out = re.sub(r"[ \t]+", " ", out)
        out = re.sub(r"\n{3,}", "\n\n", out)
        return out.strip()


def load_ocr_hook(spec: str | None) -> Callable[[str], str]:
    """Load a custom OCR callable from 'module.path:func_name' or return DefaultOCRNormalizer."""
    if not spec:
        return DefaultOCRNormalizer().normalize
    mod_name, sep, attr = spec.partition(":")
    if not sep or not mod_name or not attr:
        raise ValueError(f"OCR hook must be 'module:callable', got: {spec!r}")
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, attr)
    if isinstance(fn, type) and issubclass(fn, OCRNormalizer):
        return fn().normalize
    if callable(fn):
        return fn
    raise TypeError(f"OCR hook {spec!r} is not callable")
