r"""Uji fitur memakai Flask test client; tidak menyalakan server atau melatih model.

Jalankan dari root: .venv\Scripts\python.exe -m unittest discover -s tests -v
Hanya folder recordings/_codex_test_* dan ekspor sementara milik uji yang ditulis.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import Mock, patch

import app as server
from atsa import diarize, finetune, llm, session
from atsa.config import RECORDINGS_DIR, ROOT


def suggestion(label="Pembicara 2", name="Budi", evidence="Saya Budi dari operasi.", confidence="high"):
    return dict(speaker_label=label, name=name, evidence=evidence, confidence=confidence)


class FeatureTests(unittest.TestCase):
    def setUp(self):
        RECORDINGS_DIR.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="_codex_test_", dir=RECORDINGS_DIR)
        self.folder = Path(self.tmp.name).resolve()
        self.assertEqual(self.folder.parent, RECORDINGS_DIR.resolve())
        self.assertTrue(self.folder.name.startswith("_codex_test_"))
        self.export_root_created = not finetune.FINETUNE_DIR.exists()
        finetune.FINETUNE_DIR.mkdir(exist_ok=True)
        self.exports = tempfile.TemporaryDirectory(prefix="_codex_test_", dir=finetune.FINETUNE_DIR)
        self.export_base = Path(self.exports.name).resolve()
        self.assertEqual(self.export_base.parent, (ROOT / "finetune_data").resolve())
        self.events = []
        self.emit = lambda event, data: self.events.append((event, data))
        self.patches = [patch.object(server, "emit", self.emit), patch.object(server, "_session", None),
                        patch.object(server, "_reprocessing", set()), patch("atsa.vocab.load", return_value=[]),
                        patch.object(finetune, "FINETUNE_DIR", self.export_base)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.client = server.app.test_client()
        self.segments = [
            dict(id=0, start=0.0, end=2.0, text="Pak Budi, silakan.", confidence=0.9, speaker=0, corrected=None),
            dict(id=1, start=2.0, end=4.0, text="Saya Budi dari operasi.", confidence=0.5, speaker=1, corrected=None),
        ]
        self.write("transcript.json", self.segments)
        self.write("transcript_raw.json", self.segments)

    def tearDown(self):
        # Semua target penghapusan sudah diverifikasi berada dalam root uji di setUp.
        self.tmp.cleanup()
        self.exports.cleanup()
        if self.export_root_created:
            try:
                (ROOT / "finetune_data").rmdir()  # hanya berhasil bila benar-benar kosong
            except OSError:
                pass

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def engine(self):
        engine = llm.ClaudeEngine.__new__(llm.ClaudeEngine)
        engine.model_final = "model-final-uji"
        engine._json_call = Mock(return_value={"suggestions": [suggestion()]})
        engine.detect_context = Mock(return_value={"speakers": ["Budi"]})
        engine.correct = Mock(return_value=[])
        engine.summarize = Mock(return_value="# Ringkasan uji")
        return engine

    def audio(self, seconds=40, rate=16000):
        frames = array("h", (int(1800 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(seconds * rate)))
        with wave.open(str(self.folder / "audio.wav"), "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            wav.writeframes(frames.tobytes())

    def export_fixture(self):
        self.audio()
        raw = [dict(id=i, start=start, end=end, text=text, confidence=confidence)
               for i, (start, end, text, confidence) in enumerate([
                   (0, 2, "teks salah", 0.4), (3, 5, "istilah lama", 0.3),
                   (6, 8, "teks dipercaya", 0.85), (9, 11, "teks ragu", 0.2),
                   (12, 12.4, "pendek", 0.9), (0, 31, "panjang", 0.9),
                   (39, 42, "audio terpotong", 0.9),
               ])]
        final = copy.deepcopy(raw)
        final[0]["corrected"] = "teks benar"
        final[1]["text"] = "istilah baru"
        for i in (4, 5, 6):
            final[i]["corrected"] = "koreksi di luar batas"
        self.write("transcript.json", final)
        self.write("transcript_raw.json", raw)
        return raw, final

    def test_method_all_backends_final_model_and_filters(self):
        for cls in (llm.ClaudeEngine, llm.OllamaEngine, llm.ClaudeCodeEngine, llm.CodexEngine):
            with self.subTest(backend=cls.__name__):
                engine = cls.__new__(cls)
                engine.model_final = "final-uji"
                engine._json_call = Mock(return_value={"suggestions": [
                    suggestion("Pembicara 1", "Pak Budi", "Pak Budi, silakan."),
                    suggestion(), suggestion(name="Budi", confidence="low"),
                    suggestion("Pembicara 3", "Andi", "Saya Andi."),
                ]})
                result = engine.suggest_speaker_names(session.transcript_lines(self.segments), {"0": "Moderator"}, {"speakers": ["Andi"]})
                self.assertEqual(result, [suggestion()])
                args, kwargs = engine._json_call.call_args
                self.assertEqual(args[0], "final-uji")
                self.assertEqual(args[3], llm.SPEAKER_NAMES_SCHEMA)
                self.assertEqual(kwargs["effort"], "low")

    def test_method_omits_invented_names_bad_evidence_and_weak_matches(self):
        engine = self.engine()
        for invalid in (suggestion(name="Bud"), suggestion(name="Andi"),
                        suggestion(evidence="kutipan tidak ada"), suggestion(confidence="low"),
                        suggestion("Pembicara 9")):
            engine._json_call.return_value = {"suggestions": [invalid]}
            self.assertEqual(engine.suggest_speaker_names(session.transcript_lines(self.segments), {}, {}), [])

    def test_method_skips_named_and_bounds_transcript(self):
        engine = self.engine()
        self.assertEqual(engine.suggest_speaker_names(session.transcript_lines(self.segments), {"0": "A", "1": "B"}, {}), [])
        engine._json_call.assert_not_called()
        lines = [f"[00:00] Pembicara {i % 2 + 1}: " + "Agenda teknis. " * 12 for i in range(3000)]
        lines[2400] = "[40:00] Pembicara 1: Pak Budi, silakan."
        lines[2401] = "[40:02] Pembicara 2: Saya Budi dari operasi."
        excerpt = llm.speaker_excerpt(lines)
        self.assertLessEqual(len(excerpt), 25000)
        self.assertIn("Pak Budi, silakan.\n[40:02] Pembicara 2: Saya Budi", excerpt)
        self.assertIn("[...]", excerpt)

    def test_ai_pipeline_persists_suggestions_without_renaming(self):
        engine = self.engine()
        session.run_ai(engine, self.folder, self.segments, {}, "", {}, self.emit)
        self.assertEqual(session.load_speaker_suggestions(self.folder), [suggestion()])
        self.assertEqual(diarize.load_names(self.folder), {})
        self.assertIn(("speaker_suggestions", {"dir": self.folder.name, "suggestions": [suggestion()]}), self.events)
        self.assertTrue((self.folder / "summary.md").exists())

    def test_ai_suggestion_failure_does_not_break_summary(self):
        engine = self.engine()
        engine._json_call.side_effect = RuntimeError("kegagalan uji")
        with self.assertLogs("atsa.session", level="WARNING"):
            result = session.run_ai(engine, self.folder, self.segments, {}, "", {}, self.emit)
        self.assertEqual(result[3], "# Ringkasan uji")
        self.assertEqual(result[4], "")
        self.assertTrue((self.folder / "transcript.json").exists())

    def test_manual_single_speaker_and_named_skip_engine(self):
        with patch.object(session, "make_engine") as factory:
            session.suggest_saved_speakers(self.folder, self.segments, {}, {"llm_preset": "manual"}, self.emit)
            self.assertEqual(self.events, [])
            self.assertFalse((self.folder / session.SPEAKER_SUGGESTIONS_FILE).exists())
            session.suggest_saved_speakers(self.folder, self.segments[:1], {}, {}, self.emit)
            self.write("speakers.json", {"0": "Moderator", "1": "Budi"})
            session.suggest_saved_speakers(self.folder, self.segments, {}, {}, self.emit)
            factory.assert_not_called()

    def test_diarize_saved_runs_suggestion_stage(self):
        self.audio(seconds=4)
        with patch.object(diarize, "run_file", return_value=self.segments), patch.object(session, "make_engine", return_value=self.engine()):
            session.diarize_saved(self.folder, {}, 2, self.emit)
        self.assertEqual(session.load_speaker_suggestions(self.folder), [suggestion()])
        self.assertFalse(any(e == "error" for e, _ in self.events))

    def test_reprocess_runs_suggestion_stage(self):
        engine = self.engine()
        engine.model_live = "live-uji"
        with patch.object(session, "make_engine", return_value=engine):
            session.reprocess(self.folder, {}, self.emit)
        self.assertEqual(session.load_speaker_suggestions(self.folder), [suggestion()])
        self.assertTrue(any(e == "done" for e, _ in self.events))

    def test_named_during_ai_request_is_not_suggested(self):
        engine = self.engine()
        def answer(*args, **kwargs):
            self.write("speakers.json", {"1": "Nama pengguna"})
            return {"suggestions": [suggestion()]}
        engine._json_call.side_effect = answer
        session.suggest_saved_speakers(self.folder, self.segments, {}, {}, self.emit, engine)
        self.assertEqual(session.load_speaker_suggestions(self.folder), [])

    def test_old_suggestions_cleared_if_new_diarization_ai_fails(self):
        self.write(session.SPEAKER_SUGGESTIONS_FILE, [suggestion()])
        with patch.object(session, "make_engine", side_effect=llm.LLMUnavailable("AI uji tidak tersedia")):
            with self.assertLogs("atsa.session", level="WARNING"):
                session.suggest_saved_speakers(self.folder, self.segments, {}, {}, self.emit)
        self.assertEqual(session.load_speaker_suggestions(self.folder), [])

    def test_suggestion_endpoints_accept_and_dismiss(self):
        url = f"/api/speaker-suggestions/{self.folder.name}"
        self.assertEqual(self.client.get(url).json, {"suggestions": []})
        self.write(session.SPEAKER_SUGGESTIONS_FILE, [suggestion()])
        self.assertEqual(self.client.get(url).json["suggestions"], [suggestion()])
        dismissed = self.client.post(url, json={"action": "dismiss", "speaker_label": "Pembicara 2"})
        self.assertEqual(dismissed.status_code, 200)
        self.assertEqual(dismissed.json["suggestions"], [])
        self.assertEqual(diarize.load_names(self.folder), {})
        self.write(session.SPEAKER_SUGGESTIONS_FILE, [suggestion()])
        accepted = self.client.post(url, json={"action": "accept", "speaker_label": "Pembicara 2", "name": "Abaikan input ini"})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json["names"], {"1": "Budi"})
        self.assertEqual(accepted.json["suggestions"], [])
        self.assertIn("Budi:", (self.folder / "transcript.txt").read_text(encoding="utf-8"))
        self.assertIn("Budi:", (self.folder / "transcript.srt").read_text(encoding="utf-8"))
        self.assertTrue(any(e == "speakers" and d["dir"] == self.folder.name for e, d in self.events))
        self.assertEqual(self.client.post(url, json={"action": "accept", "speaker_label": "Pembicara 2"}).status_code, 404)

    def test_accept_all_by_reviewing_each_suggestion_and_manual_rename(self):
        self.write(session.SPEAKER_SUGGESTIONS_FILE, [suggestion(), suggestion("Pembicara 1", "Moderator", "Pak Budi, silakan.")])
        for label in ("Pembicara 1", "Pembicara 2"):
            response = self.client.post(f"/api/speaker-suggestions/{self.folder.name}", json={"action": "accept", "speaker_label": label})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(diarize.load_names(self.folder), {"0": "Moderator", "1": "Budi"})
        self.write(session.SPEAKER_SUGGESTIONS_FILE, [suggestion()])
        session.rename_speakers(self.folder, {"1": "Pilihan pengguna"})
        self.assertEqual(session.load_speaker_suggestions(self.folder), [])

    def test_new_post_routes_require_json_and_validate_bodies(self):
        routes = [f"/api/speaker-suggestions/{self.folder.name}", "/api/finetune/export", "/api/finetune/open-folder/tidak-ada"]
        for route in routes:
            self.assertEqual(self.client.post(route, data="{}").status_code, 415)
        for body in ([], None, {"action": "other"}, {"action": "accept", "speaker_label": 2}):
            self.assertEqual(self.client.post(routes[0], data=json.dumps(body), content_type="application/json").status_code, 400)
        for body in ([], None, {"include_trusted": "true"}, {"dir": []}):
            self.assertEqual(self.client.post(routes[1], data=json.dumps(body), content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get("/api/speaker-suggestions/tidak-ada").status_code, 404)

    def test_dataset_corrections_audio_padding_and_source_integrity(self):
        self.export_fixture()
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.iterdir()}
        report = finetune.build_dataset([self.folder], self.export_base / "default")
        self.assertEqual(report["segments"], 2)
        self.assertEqual(report["corrected_segments"], 2)
        self.assertEqual(report["trusted_segments"], 0)
        self.assertEqual(report["skipped_segments"], 5)
        self.assertEqual(report["recordings"], 1)
        self.assertAlmostEqual(report["total_seconds"], 4.6)
        metadata = Path(report["folder"]) / "metadata.jsonl"
        rows = [json.loads(line) for line in metadata.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["text"] for r in rows], ["teks benar", "istilah baru"])
        for row in rows:
            self.assertEqual(set(row), {"audio", "text", "duration", "source_dir"})
            with wave.open(str(metadata.parent / row["audio"]), "rb") as clip:
                self.assertEqual((clip.getframerate(), clip.getnchannels(), clip.getsampwidth()), (16000, 1, 2))
                self.assertAlmostEqual(clip.getnframes() / 16000, row["duration"])
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.iterdir()})

    def test_export_endpoint_optional_trusted_and_open_folder(self):
        self.export_fixture()
        response = self.client.post("/api/finetune/export", json={"dir": self.folder.name, "include_trusted": True})
        self.assertEqual(response.status_code, 200)
        report = response.json
        self.assertEqual(report["segments"], 3)
        self.assertEqual(report["trusted_segments"], 1)
        self.assertAlmostEqual(report["total_seconds"], 7.0)
        with patch.object(server.os, "startfile") as startfile:
            opened = self.client.post(f"/api/finetune/open-folder/{report['export_id']}", json={})
            self.assertEqual(opened.status_code, 200)
            startfile.assert_called_once_with(Path(report["folder"]))
            self.assertEqual(self.client.post("/api/finetune/open-folder/tidak-ada", json={}).status_code, 404)
            self.assertEqual(self.client.post("/api/finetune/open-folder/..", json={}).status_code, 404)
        with patch.object(server, "_reprocessing", {"uji"}):
            self.assertEqual(self.client.post("/api/finetune/export", json={}).status_code, 409)

    def test_vocab_correction_even_without_raw_and_bad_audio_report(self):
        self.audio(seconds=4)
        (self.folder / "transcript_raw.json").unlink()
        with patch("atsa.vocab.load", return_value=[{"wrong": "Budi", "right": "Budy"}]):
            report = finetune.build_dataset([self.folder], self.export_base / "vocab")
        self.assertEqual(report["segments"], 2)
        # Rekaman ATSA asli 48 kHz stereo: format lain di-resample, bukan ditolak.
        self.audio(seconds=4, rate=8000)
        with patch("atsa.vocab.load", return_value=[{"wrong": "Budi", "right": "Budy"}]):
            report = finetune.build_dataset([self.folder], self.export_base / "resampled")
        self.assertEqual(report["segments"], 2)
        self.assertEqual(report["errors"], [])
        for line in (Path(report["folder"]) / "metadata.jsonl").read_text(encoding="utf-8").splitlines():
            with wave.open(str(Path(report["folder"]) / json.loads(line)["audio"])) as clip:
                self.assertEqual((clip.getframerate(), clip.getnchannels()), (16000, 1))
        (self.folder / "audio.wav").write_bytes(b"bukan audio")
        report = finetune.build_dataset([self.folder], self.export_base / "bad-audio")
        self.assertEqual(report["segments"], 0)
        self.assertEqual(len(report["errors"]), 1)

    def test_empty_dataset_and_training_script_metadata_reader(self):
        report = finetune.build_dataset([], self.export_base / "empty")
        self.assertEqual(report["total_hours"], 0)
        self.assertEqual((Path(report["folder"]) / "metadata.jsonl").read_text(), "")
        self.export_fixture()
        report = finetune.build_dataset([self.folder], self.export_base / "for-training")
        spec = importlib.util.spec_from_file_location("finetune_script_uji", ROOT / "tools" / "finetune_whisper_lora.py")
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)  # hanya pembaca metadata, tanpa mengimpor torch/transformers
        rows = script.read_metadata(Path(report["folder"]) / "metadata.jsonl")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(Path(r["audio"]).is_file() for r in rows))


if __name__ == "__main__":
    unittest.main()
