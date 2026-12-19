"""Latih Whisper large-v3-turbo dengan LoRA lalu konversi ke CTranslate2.

Skrip mandiri, HANYA berjalan bila dipanggil langsung. ATSA tidak memanggilnya.
Gunakan lingkungan Python terpisah dengan GPU CUDA dan ruang disk/RAM cukup.
Requirements (tidak ditambahkan ke requirements.txt aplikasi):
    pip install "torch>=2.6,<3" "transformers>=4.51,<5" "peft>=0.15,<0.19" \
        "accelerate>=1.2,<2" "ctranslate2>=4.6,<5" numpy safetensors
Pasang build torch yang sesuai CUDA dari https://pytorch.org/get-started/locally/.

Contoh dari root ATSA (PowerShell, setelah memasang requirements di atas):
    python tools/finetune_whisper_lora.py finetune_data/20261219_120000/metadata.jsonl --name rapat-id
    python tools/finetune_whisper_lora.py --help

Audio metadata relatif terhadap metadata.jsonl. Hanya WAV PCM 16-bit mono 16 kHz,
1..30 detik diterima. Tinjau koreksi AI sebelum melatih karena belum tentu benar.
Evaluasi loss memakai rekaman terpisah bila ada >=2 source_dir; satu rekaman
tidak memiliki evaluasi otomatis. Ukur WER pada audio uji terpisah sebelum dipakai.
Adapter disimpan, digabung ke model dasar, lalu dikonversi dengan CLI resmi:
    ct2-transformers-converter --model <merged> --output_dir models/whisper/<name> \
        --copy_files tokenizer.json preprocessor_config.json --quantization float16
Pilih jalur absolut models/whisper/<name> sebagai whisper_model di konfigurasi
ATSA setelah pelatihan selesai. Skrip tidak mengubah config.json.

Rujukan API:
https://huggingface.co/docs/peft/developer_guides/lora
https://github.com/huggingface/peft/issues/1988
https://opennmt.net/CTranslate2/guides/transformers.html#whisper
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path


def read_metadata(path: Path) -> list[dict]:
    """Validasi metadata sebelum mengunduh atau memuat model besar."""
    rows = []
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                audio = (path.parent / row["audio"]).resolve()
                text = row["text"].strip()
                if not text:
                    raise ValueError("teks kosong")
                with wave.open(str(audio), "rb") as wav:
                    if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000):
                        raise ValueError("audio harus PCM 16-bit mono 16 kHz")
                    if not 1 <= wav.getnframes() / 16000 <= 30:
                        raise ValueError("durasi harus 1..30 detik")
                rows.append({**row, "audio": str(audio), "text": text})
            except (OSError, ValueError, KeyError, TypeError, AttributeError, wave.Error, EOFError) as e:
                raise ValueError(f"Metadata baris {number}: {e}") from e
    if not rows:
        raise ValueError("Dataset kosong")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--name", required=True, help="Nama folder model baru, mis. rapat-id")
    parser.add_argument("--language", default="Indonesian", help="Bahasa label dataset, mis. Indonesian/en")
    parser.add_argument("--epochs", type=float, default=3)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--gradient-accumulation", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--eval-ratio", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--quantization", choices=["float16", "int8_float16", "int8"], default="float16")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.name):
        parser.error("--name hanya boleh huruf, angka, tanda minus/underscore (maksimal 64 karakter)")
    if (not math.isfinite(args.epochs) or args.epochs <= 0 or args.batch_size < 1
            or args.gradient_accumulation < 1 or not math.isfinite(args.learning_rate)
            or args.learning_rate <= 0 or not 0 <= args.eval_ratio < 1):
        parser.error("Parameter pelatihan di luar batas")
    metadata = args.metadata.resolve()
    rows = read_metadata(metadata)
    root = Path(__file__).resolve().parent.parent
    work = metadata.parent / f"lora_{args.name}"
    target = root / "models" / "whisper" / args.name
    if work.exists() or target.exists():
        parser.error("Folder pelatihan/model sudah ada; pilih --name baru agar hasil lama tidak tertimpa")
    converter = shutil.which("ct2-transformers-converter")
    if not converter:
        candidate = Path(sys.executable).parent / "ct2-transformers-converter.exe"
        converter = str(candidate) if candidate.is_file() else None
    if not converter:
        parser.error("ct2-transformers-converter tidak ditemukan; pasang ctranslate2 di lingkungan pelatihan")

    # Impor berat hanya setelah validasi dan hanya saat pengguna menjalankan skrip ini.
    import numpy as np
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (Trainer, TrainingArguments, WhisperForConditionalGeneration,
                              WhisperProcessor, WhisperTokenizerFast, set_seed)

    if not torch.cuda.is_available():
        parser.error("Contoh pelatihan ini memerlukan GPU CUDA")
    set_seed(args.seed)
    base = "openai/whisper-large-v3-turbo"
    processor = WhisperProcessor.from_pretrained(base, language=args.language, task="transcribe")
    processor.tokenizer = WhisperTokenizerFast.from_pretrained(base, language=args.language, task="transcribe")
    processor.tokenizer.set_prefix_tokens(language=args.language, task="transcribe", predict_timestamps=False)
    model = WhisperForConditionalGeneration.from_pretrained(base)
    model.config.use_cache = False
    model.generation_config.forced_decoder_ids = None
    model.generation_config.language = args.language
    model.generation_config.task = "transcribe"
    # PeftModel generik: wrapper SEQ_2_SEQ_LM meneruskan input_ids yang tidak diterima Whisper.
    model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05,
                                           target_modules=["q_proj", "v_proj"], bias="none"))
    model.print_trainable_parameters()
    decoder_start = model.config.decoder_start_token_id

    class AudioDataset(torch.utils.data.Dataset):
        def __init__(self, records):
            self.records = records

        def __len__(self):
            return len(self.records)

        def __getitem__(self, index):
            row = self.records[index]
            with wave.open(row["audio"], "rb") as wav:
                audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
            features = processor.feature_extractor(audio, sampling_rate=16000).input_features[0]
            labels = processor.tokenizer(row["text"]).input_ids
            if len(labels) > model.config.max_target_positions:
                raise ValueError("Teks terlalu panjang untuk Whisper; tinjau metadata/segmentasi")
            return {"input_features": features, "labels": labels}

    def collate(batch):
        features = processor.feature_extractor.pad(
            [{"input_features": row["input_features"]} for row in batch], return_tensors="pt")
        labels = processor.tokenizer.pad([{"input_ids": row["labels"]} for row in batch], return_tensors="pt")
        ids = labels["input_ids"].masked_fill(labels.attention_mask.ne(1), -100)
        if (ids[:, 0] == decoder_start).all().item():
            ids = ids[:, 1:]
        features["labels"] = ids
        return features

    sources = sorted({row.get("source_dir", "") for row in rows})
    random.Random(args.seed).shuffle(sources)
    n_eval = min(len(sources) - 1, max(1, round(len(sources) * args.eval_ratio))) if args.eval_ratio and len(sources) > 1 else 0
    eval_sources = set(sources[:n_eval])
    train = AudioDataset([r for r in rows if r.get("source_dir", "") not in eval_sources])
    evaluate = AudioDataset([r for r in rows if r.get("source_dir", "") in eval_sources]) if n_eval else None
    print(f"Data: {len(train)} latih, {len(evaluate) if evaluate else 0} evaluasi (dipisah per rekaman).")
    training = TrainingArguments(
        output_dir=str(work / "checkpoints"), num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size, per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.gradient_accumulation, learning_rate=args.learning_rate,
        fp16=True, gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        eval_strategy="epoch" if evaluate else "no", save_strategy="epoch", save_total_limit=2,
        logging_steps=10, report_to=[], remove_unused_columns=False, label_names=["labels"], seed=args.seed,
    )
    trainer = Trainer(model=model, args=training, train_dataset=train, eval_dataset=evaluate, data_collator=collate)
    # Wrapper PEFT punya **kwargs; loss Whisper tidak menerima num_items_in_batch.
    trainer.model_accepts_loss_kwargs = False
    trainer.train()
    model.save_pretrained(work / "adapter")
    merged = model.merge_and_unload()
    merged.config.use_cache = True
    merged_dir = work / "merged"
    merged.save_pretrained(merged_dir, safe_serialization=True)
    processor.save_pretrained(merged_dir)
    subprocess.run([converter, "--model", str(merged_dir), "--output_dir", str(target),
                    "--copy_files", "tokenizer.json", "preprocessor_config.json",
                    "--quantization", args.quantization], check=True)
    print(f"Selesai. Isi whisper_model di konfigurasi ATSA dengan jalur: {target}")


if __name__ == "__main__":
    main()
