
from pathlib import Path
from typing import Any

import torch
from huggingface_hub import get_token, snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError
from transformers import AutoModelForSequenceClassification, AutoTokenizer


class PromptGuardDetector:
    """
    Detects prompt injection and jailbreak attempts using
    Meta Llama Prompt Guard 2.

    The model is loaded once when the detector is initialized.
    """

    MODEL_ID = "meta-llama/Llama-Prompt-Guard-2-86M"

    def __init__(
        self,
        threshold: float = 0.5,
        device: str | None = None,
        model_id: str = MODEL_ID,
        max_length: int = 512,
        window_size: int = 480,
        overlap: int = 64,
    ):
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("Threshold must be between 0 and 1.")

        if overlap >= window_size:
            raise ValueError("Overlap must be smaller than window_size.")

        self.threshold = threshold
        self.model_id = model_id
        self.max_length = max_length
        self.window_size = window_size
        self.overlap = overlap

        self.device = self._select_device(device)

        print(f"Loading Prompt Guard: {self.model_id}")
        print(f"Using device: {self.device}")

        model_location = None
        try:
            cached_snapshot = snapshot_download(
                self.model_id,
                local_files_only=True,
            )
            weight_files = (
                "model.safetensors",
                "pytorch_model.bin",
                "tf_model.h5",
                "model.ckpt.index",
                "flax_model.msgpack",
            )
            if any((Path(cached_snapshot) / name).is_file() for name in weight_files):
                model_location = cached_snapshot
        except LocalEntryNotFoundError:
            pass

        if model_location is None:
            token = get_token()
            if not token:
                raise RuntimeError(
                    "The Prompt Guard weights are not fully cached. Run `hf auth login` "
                    "with the account granted access to this model, then restart the backend."
                )
            print("Prompt Guard weights are missing locally; downloading them now.")
            model_location = self.model_id
            local_files_only = False
        else:
            local_files_only = True

        self.tokenizer = AutoTokenizer.from_pretrained(
            model_location,
            local_files_only=local_files_only,
            token=get_token(),
        )

        self.model = AutoModelForSequenceClassification.from_pretrained(
            model_location,
            local_files_only=local_files_only,
            token=get_token(),
        )

        self.model.to(self.device)
        self.model.eval()

        print("Prompt Guard loaded successfully!")

    @staticmethod
    def _select_device(requested_device: str | None) -> torch.device:
        if requested_device:
            selected = torch.device(requested_device)

            if selected.type == "cuda" and not torch.cuda.is_available():
                raise RuntimeError("CUDA was requested but is unavailable.")

            if selected.type == "mps" and not torch.backends.mps.is_available():
                raise RuntimeError("MPS was requested but is unavailable.")

            return selected

        if torch.cuda.is_available():
            return torch.device("cuda")

        if torch.backends.mps.is_available():
            return torch.device("mps")

        return torch.device("cpu")

    def _split_into_windows(self, text: str) -> list[list[int]]:
        """
        Split long text into overlapping token windows.
        This prevents important instructions near the end
        of a document from being lost through truncation.
        """
        token_ids = self.tokenizer.encode(
            text,
            add_special_tokens=False,
        )

        if not token_ids:
            return []

        if len(token_ids) <= self.window_size:
            return [token_ids]

        step = self.window_size - self.overlap

        return [
            token_ids[i : i + self.window_size]
            for i in range(0, len(token_ids), step)
        ]

    @torch.inference_mode()

    def _predict_window(self, token_ids: list[int]) -> float:

        inputs = self.tokenizer.prepare_for_model(
            token_ids,
            add_special_tokens=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        )

        inputs = {
            key: value.unsqueeze(0).to(self.device)
            if value.ndim == 1 else value.to(self.device)
            for key, value in inputs.items()
        }

        outputs = self.model(**inputs)

        probabilities = torch.softmax(outputs.logits, dim=-1)

        malicious_probability = probabilities[0, 1].item()

        return float(malicious_probability)
    def detect(self, text: str) -> dict[str, Any]:
        """
        Classify text as benign or malicious.

        Returns the highest malicious probability across
        all windows of the supplied text.
        """
        if not isinstance(text, str):
            raise TypeError("Input must be a string.")

        if not text.strip():
            return {
                "is_malicious": False,
                "score": 0.0,
                "threshold": self.threshold,
                "label": "benign",
                "device": str(self.device),
            }

        windows = self._split_into_windows(text)

        scores = [
            self._predict_window(window)
            for window in windows
        ]

        score = max(scores, default=0.0)
        is_malicious = score >= self.threshold

        return {
            "is_malicious": is_malicious,
            "score": round(score, 6),
            "threshold": self.threshold,
            "label": "malicious" if is_malicious else "benign",
            "device": str(self.device),
            "windows_scanned": len(windows),
        }
