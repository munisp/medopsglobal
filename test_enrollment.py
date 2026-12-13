import unittest, os
from unittest.mock import patch
import enrollment as en


class Enrollment(unittest.TestCase):
    def setUp(self):
        cfg = patch.dict(
            os.environ,
            dict(
                EDI_PROVIDER="stedi",
                EDI_STEDI_ID="TESTX",
                EDI_BILLING_NPI="1234567893",
                EDI_PAYER="ABC",
                EDI_GUIDES="837P",
                EDI_ENROLLMENT_IDS='{"835":"ref","837P":"ref"}',
            ),
            clear=True,
        )
        cfg.start()
        self.addCleanup(cfg.stop)
        self.directory = {
            "payer": dict(
                stediId="TESTX",
                primaryPayerId="ABC",
                transactionSupport={
                    "professionalClaimSubmission": "ENROLLMENT_REQUIRED",
                    "claimPayment": "ENROLLMENT_REQUIRED",
                },
            )
        }
        self.record = dict(
            id="ref",
            status="LIVE",
            provider={"npi": "1234567893"},
            payer=dict(stediPayerId="TESTX", submittedPayerIdOrAlias="ABC"),
            transactions=dict(
                professionalClaimSubmission=dict(enroll=True),
                claimPayment=dict(enroll=True),
            ),
        )
        mock = patch.object(
            en,
            "get",
            side_effect=lambda url: (
                self.directory if url == en.DIRECTORY + "TESTX" else self.record
            ),
        )
        self.get = mock.start()
        self.addCleanup(mock.stop)

    def test_route(self):
        self.assertEqual(en.verify(), {"837P": "LIVE", "835": "LIVE"})
        self.assertEqual(self.get.call_count, 2)

    def test_mismatch(self):
        for change in [
            dict(status="PROVISIONING"),
            dict(provider=dict(npi="other")),
            dict(id="other"),
            dict(transactions={}),
            dict(payer={}),
        ]:
            original = self.record
            self.record = dict(original, **change)
            with self.assertRaises((KeyError, ValueError)):
                en.verify()
            self.record = original

    def test_no_enrollment_needed(self):
        self.directory["payer"]["transactionSupport"][
            "professionalClaimSubmission"
        ] = "SUPPORTED"
        os.environ["EDI_ENROLLMENT_IDS"] = '{"835":"ref"}'
        self.assertEqual(en.verify()["837P"], "SUPPORTED")
        self.directory["payer"]["transactionSupport"][
            "professionalClaimSubmission"
        ] = "NOT_SUPPORTED"
        with self.assertRaises(ValueError):
            en.verify()

    def test_optional_alias(self):
        del self.record["payer"]["submittedPayerIdOrAlias"]
        self.assertEqual(en.verify()["835"], "LIVE")
        self.directory["payer"].update(aliases=["ABC"], primaryPayerId="new")
        with self.assertRaises(ValueError):
            en.verify()

    def test_provider(self):
        row = ["NM1", "85", "2", "Practice", "", "", "", "", "XX", "1234567893"]
        self.assertEqual(en.verify("837P", [row]), {"837P": "LIVE"})
        row[-1] = "other"
        with self.assertRaises(ValueError):
            en.verify("837P", [row])
