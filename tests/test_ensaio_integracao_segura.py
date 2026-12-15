import contextlib
import io
import json
import unittest
from unittest.mock import patch

from scripts.ensaio_integracao_segura import main, run_case


class SafeIntegrationTests(unittest.TestCase):
    def test_success_is_virtual_and_ends_inactive(self):
        result = run_case(b"OK\r\n")
        self.assertTrue(result["diagnostico_simulado_ok"])
        self.assertTrue(result["pulso_virtual"])
        self.assertTrue(result["inativo_ao_final"])
        self.assertTrue(result["somente_comando_diagnostico"])
        self.assertTrue(result["serial_virtual_encerrada"])

    def test_bad_reply_never_starts_virtual_pulse(self):
        for reply in (b"", b"ERRO", b"PRONTO"):
            with self.subTest(reply=reply):
                result = run_case(reply)
                self.assertFalse(result["diagnostico_simulado_ok"])
                self.assertFalse(result["pulso_virtual"])
                self.assertTrue(result["inativo_ao_final"])

    def test_missing_confirmation_blocks_retry(self):
        result = run_case(b"OK\n", missing_confirmation=True)
        self.assertTrue(result["falha_virtual"])
        self.assertTrue(result["nova_tentativa_bloqueada"])
        self.assertTrue(result["inativo_ao_final"])
        self.assertFalse(result["pulso_virtual"])

    def test_cli_reports_success_without_opening_real_serial(self):
        output = io.StringIO()
        with patch("serial.Serial", side_effect=AssertionError("Porta física proibida")) as serial:
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(), 0)
            serial.assert_not_called()
        report = json.loads(output.getvalue())
        self.assertTrue(report["aprovado"])
        self.assertEqual(report["modo"], "OFFLINE - SEM HARDWARE")
