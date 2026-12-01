"""Optional second local visual classifier for ambiguous text regions."""

import numpy as np
from PIL import Image, ImageOps

from .common import verify_assets


VISION_REV = "89644892e4d85e24eaac8bacfd4f463576704203"
FILES = ("config.json", "generation_config.json", "preprocessor_config.json", "video_preprocessor_config.json",
         "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt", "chat_template.json", "model.safetensors")
DESCRIPTIONS = {
    "handwriting": "written by a person with a pen, including neat handwritten block letters",
    "printed": "machine typeset or printed, including typed words that were scanned or photographed",
    "mixed": "clearly includes both machine-printed glyphs and handwriting",
    "unclear": "no clearly legible text, or the source of the strokes cannot be determined",
}


def frame(image):
    im = Image.fromarray(image).convert("RGB")
    scale = min(4., 144 / im.height, 1064 / im.width)
    im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.Resampling.LANCZOS)
    return ImageOps.expand(im, border=(10, 9, 10, 9), fill="white")


class VisionCheck:
    def __init__(self, cache, device):
        import torch
        from transformers import AutoProcessor, Qwen3VLForConditionalGeneration

        verify_assets(cache, [f"printmask-vlm/{name}" for name in FILES])
        source = cache / "printmask-vlm"
        self.device, self.torch = device, torch
        self.processor = AutoProcessor.from_pretrained(source, local_files_only=True, trust_remote_code=False)
        self.processor.tokenizer.padding_side = "left"
        self.model = Qwen3VLForConditionalGeneration.from_pretrained(source, local_files_only=True, use_safetensors=True,
                     dtype=torch.bfloat16 if device == "cuda" else torch.float32, attn_implementation="sdpa").to(device).eval()
        self.ids = [self.processor.tokenizer.encode(letter, add_special_tokens=False)[0] for letter in "ABCD"]

    def full_votes(self, images, labels):
        choices = "\n".join(f"{letter}: {DESCRIPTIONS[c]}" for letter, c in zip("ABCD", labels))
        if len(labels) == 2:
            prompt = ("Does the lettering predominantly come from a printer or from a person's pen? "
                      "Inspect mechanical regularity, letter spacing, serifs, stroke joins, and variations in shape. "
                      "Color and language do not matter. Give the single letter A or B.\n" + choices)
        else:
            prompt = ("Classify the visual origin of this scanned text. Judge individual shapes, stroke weight, "
                      "letter spacing, alignment, and repeated glyphs. Ink color and what the words say are irrelevant. "
                      "A math symbol can be handwritten or typeset. Answer with one of A, B, C, D.\n" + choices)
        ids = self.ids[:len(labels)]
        results = []
        for start in range(0, len(images), 5):
            conversations = [[{"role": "user", "content": [{"type": "image", "image": im}, {"type": "text", "text": prompt}]}]
                             for im in images[start:start + 5]]
            inputs = self.processor.apply_chat_template(conversations, add_generation_prompt=True, tokenize=True,
                     return_dict=True, return_tensors="pt", padding=True).to(self.device)
            with self.torch.inference_mode():
                logits = self.model(**inputs, logits_to_keep=1).logits[:, -1, :].float()
                probs = logits[:, ids].softmax(-1).cpu().numpy()
                allowed = logits[:, ids].logsumexp(-1).sub(logits.logsumexp(-1)).exp().cpu().numpy()
            for p, mass in zip(probs, allowed):
                j = int(np.argmax(p))
                results.append(dict(label=labels[j] if mass >= .10 and p[j] >= .57 else "unclear",
                                    top_label=labels[j], score=round(float(p[j]), 4), allowed_mass=round(float(mass), 4)))
        return results

    def classify(self, images):
        framed = [frame(im) for im in images]
        area_vote = self.full_votes(framed, ("printed", "unclear", "mixed", "handwriting"))
        shape_vote = self.full_votes(framed, ("printed", "handwriting"))
        results = []
        for area, shape in zip(area_vote, shape_vote):
            label = "unclear"
            if (area["label"] == "printed" and area["score"] >= .76
                    and not (shape["label"] == "handwriting" and shape["score"] >= .86)):
                label = "printed"
            elif area["label"] == shape["label"] and area["score"] >= .62 and shape["score"] >= .81:
                label = area["label"]
            elif area["label"] == "mixed" and area["score"] >= .84:
                label = "mixed"
            results.append(dict(label=label, votes=[area, shape]))
        return results
