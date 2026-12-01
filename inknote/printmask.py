"""Local evidence for separating typeset text from scans."""

from collections import defaultdict
from dataclasses import dataclass
import math
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image
import pymupdf as pdf

from .common import sha256


CLASSIFIER_REV = "61c5520e3c3b9399b04428b3ce172821688714c6"
CLASSIFIER_NAME = "text-type-resnet18/resnet18_text_classifier_final.pth"
CLASSIFIER_SHA = "8e630733fc40e4a46956856e770222772bcde7f73724752708742eda96696834"
MASK_METHOD = "visible-pdf-print-and-raster-screen/2"


def strong_print_conflict(scores):
    return len(scores) == 2 and min(scores) >= .945


class TextType:
    def __init__(self, cache, device):
        import torch
        from packaging.version import Version
        from torchvision.models import resnet18

        if Version(torch.__version__) < Version("2.6"):
            raise ValueError("The local print classifier needs PyTorch 2.6 or later with safe weights loading")
        asset = cache / CLASSIFIER_NAME
        if not asset.is_file() or sha256(asset) != CLASSIFIER_SHA:
            raise ValueError("Missing or altered pinned print classifier. Fetch the public printmask asset first.")
        self.torch, self.device = torch, device
        torch.set_num_threads(3)
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("CUDA unavailable for printmask; rerun audit with --device cpu")
        self.model = resnet18(weights=None)
        self.model.fc = torch.nn.Linear(self.model.fc.in_features, 2)
        state = torch.load(asset, map_location="cpu", weights_only=True)
        self.model.load_state_dict(state, strict=True)
        self.model = self.model.to(device).eval()
        self.mean = torch.tensor([.485, .456, .406], device=device).view(1, 3, 1, 1)
        self.std = torch.tensor([.229, .224, .225], device=device).view(1, 3, 1, 1)

    def probabilities(self, images):
        """ImageNet-normalized probability of the printed class, one per line image."""
        result = []
        for start in range(0, len(images), 24):
            batch = np.stack([np.asarray(Image.fromarray(x).convert("RGB").resize((512, 128), Image.Resampling.BILINEAR))
                              for x in images[start:start + 24]])
            tensor = self.torch.from_numpy(batch).to(self.device).permute(0, 3, 1, 2).float().div_(255.)
            with self.torch.inference_mode():
                result.extend(self.model((tensor - self.mean) / self.std).softmax(1)[:, 1].cpu().tolist())
        return result


def rgb_page(page, dpi):
    image = page.get_pixmap(dpi=dpi, colorspace=pdf.csRGB, alpha=False)
    return np.frombuffer(image.samples, np.uint8).reshape(image.height, image.width, 3)


def native_text_removed(document):
    """Create an in-memory copy with the visible text operators removed, preserving image and vector art."""
    clone = pdf.open(stream=document.tobytes(), filetype="pdf")
    for page in clone:
        if any(span["type"] != 3 and span.get("opacity", 1.) > 0 for span in page.get_texttrace()):
            page.add_redact_annot(page.rect * page.derotation_matrix, fill=False, cross_out=False)
            page.apply_redactions(images=pdf.PDF_REDACT_IMAGE_NONE, graphics=pdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pdf.PDF_REDACT_TEXT_REMOVE)
    return clone


def type_pixels(original, no_text):
    if original.shape != no_text.shape:
        raise ValueError("The original render and its text-filtered copy are misaligned")
    old, new = cv2.cvtColor(original, cv2.COLOR_RGB2GRAY), cv2.cvtColor(no_text, cv2.COLOR_RGB2GRAY)
    return np.abs(new.astype(np.int16) - old.astype(np.int16)) >= 8


def slice_box(img, box):
    x, y, r, b = box
    return img[y:b, x:r]


@dataclass
class TokenShape:
    ink: np.ndarray
    aspect: float


def word_shape(image):
    if not image.size:
        return None
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    mask = image < 185
    ys, xs = np.nonzero(mask)
    if len(xs) < 15 or np.ptp(ys) < 5 or np.ptp(xs) < 12:
        return None
    cropped = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    ink = cv2.resize(cropped.astype(np.float32), (100, 38), interpolation=cv2.INTER_LINEAR) > .47
    return TokenShape(ink, cropped.shape[1] / cropped.shape[0])


def shape_similarity(left, right):
    if abs(math.log(left.aspect / right.aspect)) > .23:
        return 0.
    a, b = left.ink, right.ink
    denom = int(a.sum()) + int(b.sum())
    if not denom:
        return 0.
    padded = np.pad(b, 2)
    h, w = a.shape
    return max(2 * np.count_nonzero(a & padded[y:y + h, x:x + w]) / denom for y in range(5) for x in range(5))


class TypeTemplates:
    def __init__(self):
        self.words = defaultdict(list)

    def add(self, word, image):
        token = word.strip(".,:;!?()[]").lower()
        if re.fullmatch(r"[a-z]{4,18}", token) and len(self.words[token]) < 14:
            shape = word_shape(image)
            if shape:
                self.words[token].append(shape)

    def score(self, word, image):
        token = word.strip(".,:;!?()[]").lower()
        if token not in self.words:
            return None
        test = word_shape(image)
        if not test:
            return None
        return max(shape_similarity(test, t) for t in self.words[token])
