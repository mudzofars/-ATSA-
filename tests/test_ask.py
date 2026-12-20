import json
import tempfile
import unittest
from pathlib import Path

import app
import atsa.ask as ask


def make_meeting(root: Path, d: str, name: str, start: str, lines: list[tuple[int, str]], summary: str = ""):
    f = root / d
    f.mkdir(parents=True)
    segs = [{"id": i, "start": i * 30.0, "end": i * 30 + 25.0, "text": t, "confidence": 0.9, "speaker": s}
            for i, (s, t) in enumerate(lines)]
    (f / "transcript.json").write_text(json.dumps(segs), encoding="utf-8")
    (f / "session.json").write_text(json.dumps({"name": name, "started_at": start, "duration_sec": 90}), encoding="utf-8")
    (f / "speakers.json").write_text(json.dumps({"0": "Budi"}), encoding="utf-8")
    if summary:
        (f / "summary.md").write_text(summary, encoding="utf-8")


class AskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        make_meeting(self.root, "2026-10-01_A", "Rapat Anggaran", "2026-10-01T09:00:00",
                     [(0, "Anggaran turbin unit 2 disepakati 3,8 miliar."), (1, "Vendor pompa PT Sinar.")]
                     + [(0, f"Pembahasan jadwal outage dan logistik gudang nomor {i}.") for i in range(60)], "# A")
        make_meeting(self.root, "2026-11-01_B", "Kimia Air", "2026-11-01T09:00:00",
                     [(0, "Silika boiler naik."), (1, "Regenerasi resin dijadwalkan, PIC Andi.")])
        (self.root / "2026-12-01_kosong").mkdir()  # tanpa transkrip: diabaikan
        self.old = ask.RECORDINGS_DIR
        ask.RECORDINGS_DIR = self.root

    def tearDown(self):
        ask.RECORDINGS_DIR = self.old
        self.tmp.cleanup()

    def test_load_meetings_uses_names_and_skips_empty(self):
        ms = ask.load_meetings()
        self.assertEqual([m["dir"] for m in ms], ["2026-10-01_A", "2026-11-01_B"])
        self.assertIn("Budi: Anggaran", ms[0]["lines"][0]["line"])
        self.assertIn("Pembicara 2: Vendor", ms[0]["lines"][1]["line"])

    def test_full_mode_includes_everything_with_ids(self):
        mat, src = ask.build_material("apa saja?")
        self.assertIn('<rapat id="M1"', mat)
        self.assertIn("Silika boiler", mat)
        ex = [s for s in src if s["kind"] == "excerpt"]
        self.assertEqual({s["dir"] for s in ex}, {"2026-10-01_A", "2026-11-01_B"})

    def test_retrieval_mode_picks_relevant_chunk(self):
        mat, src = ask.build_material("siapa PIC regenerasi resin?", budget=1500)
        ex = [s for s in src if s["kind"] == "excerpt"]
        self.assertEqual([s["dir"] for s in ex], ["2026-11-01_B"])
        self.assertNotIn("Anggaran turbin", mat.split("<potongan_transkrip_relevan>")[1])

    def test_stemming_matches_affixes(self):
        self.assertEqual(ask.tokens("anggarannya"), ask.tokens("anggaran"))

    def test_endpoint_validation(self):
        c = app.app.test_client()
        self.assertEqual(c.post("/api/ask", data="x").status_code, 415)
        self.assertEqual(c.post("/api/ask", json={"question": " "}).status_code, 400)
        old = app.CFG.get("llm_preset")
        app.CFG["llm_preset"] = "manual"
        try:
            self.assertEqual(c.post("/api/ask", json={"question": "hai"}).status_code, 400)
        finally:
            app.CFG["llm_preset"] = old

    def test_endpoint_streams_sources_then_error_without_engine(self):
        c = app.app.test_client()
        old = dict(app.CFG)
        app.CFG.update({"llm_preset": "offline", "ollama_url": "http://127.0.0.1:9", "ollama_model": "x"})
        try:
            r = c.post("/api/ask", json={"question": "anggaran turbin?"})
            events = [json.loads(l) for l in r.get_data(as_text=True).splitlines() if l.strip()]
        finally:
            app.CFG.clear()
            app.CFG.update(old)
        self.assertEqual(events[0]["type"], "sources")
        self.assertEqual(events[-1]["type"], "error")


if __name__ == "__main__":
    unittest.main()
