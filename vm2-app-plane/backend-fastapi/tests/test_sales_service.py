from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import re
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import get_db
from app.core.security import UserScope
from app.main import app
from app.models.schemas import BulkApprovalRequest, TransactionIngestRequest
from app.routers import approval as approval_router
from app.routers import ingest as ingest_router
from app.services import sales_service


def _auth_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    if settings.API_KEY.strip():
        headers.setdefault("X-API-Key", settings.API_KEY.strip())
    return headers


class _FakeMappingsResult:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def all(self) -> list[dict]:
        return list(self._rows)

    def first(self) -> dict | None:
        return self._rows[0] if self._rows else None

    def one(self) -> dict:
        if not self._rows:
            raise AssertionError("Expected one row, got zero")
        return self._rows[0]


class _FakeExecuteResult:
    def __init__(self, rows: list[dict] | None = None, scalar: int | None = None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self) -> _FakeMappingsResult:
        return _FakeMappingsResult(self._rows)

    def fetchall(self) -> list[tuple]:
        return [tuple(r.values()) for r in self._rows]

    def scalar_one(self):
        return self._scalar


class _FakeNestedTx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _RecordingAsyncSession:
    def __init__(
        self,
        select_rows: list[dict] | None = None,
        write_returning: list[dict] | None = None,
        responder=None,
    ):
        self.select_rows = select_rows or []
        self.write_returning = write_returning or []
        self._responder = responder
        self.executed: list[tuple[str, object]] = []
        self.committed = 0
        self.rolled_back = 0

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params))
        if self._responder is not None:
            return self._responder(sql, params)
        upper = sql.strip().upper()
        if upper.startswith("SELECT"):
            return _FakeExecuteResult(rows=self.select_rows)
        if upper.startswith("UPDATE") or upper.startswith("INSERT"):
            return _FakeExecuteResult(rows=self.write_returning)
        return _FakeExecuteResult()

    def begin_nested(self):
        return _FakeNestedTx()

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1


class TestSalesServiceDecoupled(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()
    def test_compute_content_hash_matches_spec_normalization(self):
        h1 = sales_service.compute_content_hash(
            trx_id="  TRX-001 ",
            tanggal=date(2026, 12, 1),
            kota="  JAKARTA ",
            produk=" Kopi Arabika ",
            qty=2,
            harga_satuan=Decimal("50000"),
            kanal="  Direct ",
        )
        h2 = sales_service.compute_content_hash(
            trx_id="trx-001",
            tanggal="2026-12-01",
            kota="jakarta",
            produk="kopi arabika",
            qty="2",
            harga_satuan="50000",
            kanal="direct",
        )
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)

        h_diff = sales_service.compute_content_hash(
            trx_id="trx-001",
            tanggal="2026-12-01",
            kota="jakarta",
            produk="kopi arabika",
            qty="3",
            harga_satuan="50000",
            kanal="direct",
        )
        self.assertNotEqual(h1, h_diff)

    async def test_insert_transaction_skips_exact_rejected_duplicate(self):
        payload = TransactionIngestRequest(
            trx_id="TRX-REJ-1",
            tanggal="2026-12-01",
            kota="Jakarta",
            produk="Kopi",
            qty=2,
            harga_satuan=Decimal("10000"),
            kanal="direct",
        )
        c_hash = sales_service.compute_content_hash(
            trx_id=payload.trx_id,
            tanggal=payload.tanggal,
            kota=payload.kota,
            produk=payload.produk,
            qty=payload.qty,
            harga_satuan=payload.harga_satuan,
            kanal=payload.kanal,
        )
        existing_row = {
            "id": 42,
            "trx_id": "TRX-REJ-1",
            "content_hash": c_hash,
            "approval_status": "REJECTED",
            "batch_id": "OLD-BATCH",
            "ingested_at": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        }
        db = _RecordingAsyncSession(select_rows=[existing_row])

        result = await sales_service.insert_transaction(db, payload)

        self.assertEqual(result["id"], 42)
        self.assertEqual(result["approval_status"], "REJECTED")
        sql_ops = [s.strip().upper().split()[0] for s, _ in db.executed]
        self.assertNotIn("INSERT", sql_ops)
        self.assertNotIn("UPDATE", sql_ops)

    async def test_insert_transaction_updates_rejected_trx_id_inplace_case_insensitive(self):
        payload = TransactionIngestRequest(
            trx_id="  trx-fix-1 ",
            tanggal="2026-12-01",
            kota="Jakarta",
            produk="Kopi",
            qty=5,
            harga_satuan=Decimal("10000"),
            kanal="direct",
        )
        existing_row = {
            "id": 77,
            "trx_id": "TRX-FIX-1",
            "content_hash": "old-different-hash",
            "approval_status": "REJECTED",
            "batch_id": "OLD-BATCH",
            "ingested_at": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        }
        updated_returning = {
            "id": 77,
            "trx_id": "trx-fix-1",
            "approval_status": "PENDING",
            "ingested_at": datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc),
        }
        db = _RecordingAsyncSession(
            select_rows=[existing_row],
            write_returning=[updated_returning],
        )

        result = await sales_service.insert_transaction(db, payload)

        self.assertEqual(result["id"], 77)
        self.assertEqual(result["approval_status"], "PENDING")
        update_calls = [(s, p) for s, p in db.executed if "UPDATE APP.SALES_SUBMISSIONS" in s.upper()]
        self.assertEqual(len(update_calls), 1)
        self.assertIn("SYNCED_TO_DWH_AT = NULL", update_calls[0][0].upper())
        self.assertEqual(update_calls[0][1]["record_id"], 77)
        self.assertFalse(any("INSERT INTO" in s.upper() for s, _ in db.executed))

    async def test_batch_insert_skips_exact_rejected_duplicate_and_cross_batch_duplicate(self):
        row_rej = {
            "baris": 2,
            "trx_id": "TRX-REJ-1",
            "tanggal": "2026-12-01",
            "kota": "Jakarta",
            "produk": "Kopi",
            "qty": "2",
            "harga_satuan": "10000",
            "kanal": "csv",
        }
        row_pend = {
            "baris": 3,
            "trx_id": "TRX-PEND-1",
            "tanggal": "2026-12-01",
            "kota": "Bandung",
            "produk": "Teh",
            "qty": "1",
            "harga_satuan": "5000",
            "kanal": "csv",
        }
        h_rej = sales_service.compute_content_hash(**{k: row_rej[k] for k in ("trx_id", "tanggal", "kota", "produk", "qty", "harga_satuan", "kanal")})
        h_pend = sales_service.compute_content_hash(**{k: row_pend[k] for k in ("trx_id", "tanggal", "kota", "produk", "qty", "harga_satuan", "kanal")})

        db = _RecordingAsyncSession(
            select_rows=[
                {"id": 10, "trx_id": "TRX-REJ-1", "content_hash": h_rej, "approval_status": "REJECTED", "batch_id": "B-OLD-1"},
                {"id": 11, "trx_id": "TRX-PEND-1", "content_hash": h_pend, "approval_status": "PENDING", "batch_id": "B-OLD-2"},
            ]
        )

        inserted_count, skipped_dup = await sales_service.batch_insert_csv_rows(db, "B-NEW", [row_rej, row_pend])

        self.assertEqual((inserted_count, skipped_dup), (0, 2))
        self.assertFalse(any("INSERT INTO" in s.upper() for s, _ in db.executed))
        self.assertFalse(any("UPDATE APP.SALES_SUBMISSIONS" in s.upper() for s, _ in db.executed))

    async def test_batch_insert_updates_rejected_trx_id_inplace_on_modified_payload(self):
        fixed_row = {
            "baris": 2,
            "trx_id": "trx-upd-9",
            "tanggal": "2026-12-01",
            "kota": "Surabaya",
            "produk": "Matcha",
            "qty": "4",
            "harga_satuan": "15000",
            "kanal": "csv",
        }
        db = _RecordingAsyncSession(
            select_rows=[
                {
                    "id": 99,
                    "trx_id": "TRX-UPD-9",
                    "content_hash": "old-rejected-hash",
                    "approval_status": "REJECTED",
                    "batch_id": "B-OLD",
                }
            ]
        )

        inserted_count, skipped_dup = await sales_service.batch_insert_csv_rows(db, "B-FIX", [fixed_row])

        self.assertEqual((inserted_count, skipped_dup), (1, 0))
        update_calls = [(s, p) for s, p in db.executed if "UPDATE APP.SALES_SUBMISSIONS" in s.upper()]
        self.assertEqual(len(update_calls), 1)
        self.assertIn("SYNCED_TO_DWH_AT = NULL", update_calls[0][0].upper())
        self.assertIn("APPROVAL_STATUS  = 'PENDING'".replace("  ", " "), " ".join(update_calls[0][0].upper().split()))
        self.assertFalse(any("INSERT INTO" in s.upper() for s, _ in db.executed))

    async def test_batch_insert_allows_intra_batch_duplicate_for_dq_testing(self):
        dup_row_1 = {
            "baris": 2,
            "trx_id": "TRX-INTRA-DUP",
            "tanggal": "2026-12-01",
            "kota": "Medan",
            "produk": "Kopi",
            "qty": "1",
            "harga_satuan": "20000",
            "kanal": "csv",
        }
        dup_row_2 = dict(dup_row_1, baris=3)
        db = _RecordingAsyncSession(select_rows=[])

        inserted_count, skipped_dup = await sales_service.batch_insert_csv_rows(db, "B-INTRA", [dup_row_1, dup_row_2])

        self.assertEqual((inserted_count, skipped_dup), (2, 0))
        insert_calls = [(s, p) for s, p in db.executed if "INSERT INTO APP.SALES_SUBMISSIONS" in s.upper()]
        self.assertEqual(len(insert_calls), 1)
        self.assertEqual(len(insert_calls[0][1]), 2)

    def test_queries_never_reference_raw_or_stg_schemas(self):
        app_root = Path(__file__).resolve().parents[1] / "app"
        for py_file in app_root.rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"\b(raw|stg)\.", content),
                f"Forbidden raw./stg. reference found in {py_file}",
            )
            self.assertNotIn("dwh_mart", content, f"Forbidden dwh_mart reference in {py_file}")
        self.assertTrue(hasattr(sales_service, "get_submission_branch"))
        self.assertFalse(hasattr(sales_service, "get_raw_transaction_branch"))

    async def test_bulk_approve_denied_403_for_operator_and_regional_and_scoped_for_supervisor(self):
        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SALES_SUBMISSIONS" in upper and "APPROVAL_STATUS = 'PENDING'" in upper:
                self.assertIn("APP.REF_KOTA", upper)
                self.assertEqual(params.get("branch"), "Bandung")
                return _FakeExecuteResult(
                    rows=[
                        {"id": 101, "content_hash": "hash-bdg-1"},
                        {"id": 102, "content_hash": "hash-bdg-2"},
                    ]
                )
            if "UPDATE APP.SALES_SUBMISSIONS" in upper:
                return _FakeExecuteResult(rows=[{"id": 101}, {"id": 102}])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)

        async def _override_get_db():
            yield db

        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app)

        # operator & regional must receive HTTP 403
        for role in ("operator", "regional"):
            res = client.patch(
                "/api/v1/approvals/bulk",
                headers=_auth_headers({"X-User-Scope": role, "X-Branch-Id": "Bandung"}),
                json={
                    "approval_status": "APPROVED",
                    "approved_by": f"{role}-user",
                    "apply_to_all_pending": True,
                },
            )
            self.assertEqual(res.status_code, 403, f"Expected 403 for {role}, got {res.status_code}")

        self.assertEqual(len(db.executed), 0)

        # Missing selector -> HTTP 400 (and proves /bulk is NOT matched by /{record_id})
        res_bad = client.patch(
            "/api/v1/approvals/bulk",
            headers=_auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Bandung"}),
            json={"approval_status": "APPROVED", "approved_by": "spv-bdg"},
        )
        self.assertEqual(res_bad.status_code, 400)

        # supervisor only updates PENDING rows scoped to effective branch via app.ref_kota
        with patch.object(
            approval_router,
            "send_division_notification",
            new=AsyncMock(return_value=(True, "n8n:200")),
        ):
            res_ok = client.patch(
                "/api/v1/approvals/bulk",
                headers=_auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "bdg"}),
                json={
                    "approval_status": "APPROVED",
                    "approved_by": "spv-bandung",
                    "apply_to_all_pending": True,
                },
            )
        self.assertEqual(res_ok.status_code, 200, res_ok.text)
        body = res_ok.json()
        self.assertEqual(body["updated_count"], 2)
        self.assertEqual(body["skipped_conflict_count"], 0)
        self.assertEqual(body["approval_status"], "APPROVED")
        self.assertEqual(db.committed, 1)

    async def test_bulk_reject_skips_rejected_hash_conflicts_and_integrity_races(self):
        # Case 1: Pre-filtered existing REJECTED hash + intra-batch duplicate hash
        def responder_prefilter(sql: str, params):
            upper = sql.upper()
            if "UPDATE APP.SALES_SUBMISSIONS" in upper:
                self.assertEqual(sorted(params["updatable_ids"]), [1, 3])
                return _FakeExecuteResult(rows=[{"id": 1}, {"id": 3}])
            if "FROM APP.SALES_SUBMISSIONS" in upper and "APPROVAL_STATUS = 'PENDING'" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {"id": 1, "content_hash": "h-clean-1"},
                        {"id": 2, "content_hash": "h-already-rejected"},
                        {"id": 3, "content_hash": "h-dup-batch"},
                        {"id": 4, "content_hash": "h-dup-batch"},
                    ]
                )
            if "APPROVAL_STATUS = 'REJECTED'" in upper and "CONTENT_HASH = ANY" in upper:
                return _FakeExecuteResult(rows=[{"content_hash": "h-already-rejected"}])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder_prefilter)
        payload = BulkApprovalRequest(
            approval_status="REJECTED",
            approved_by="exec-reviewer",
            batch_id="BATCH-20261213",
        )
        res = await sales_service.bulk_update_approval_status(
            db=db,
            user_scope=UserScope(scope="executive", branch_id="ALL"),
            payload=payload,
        )
        self.assertEqual(res["updated_count"], 2)
        self.assertEqual(res["skipped_conflict_count"], 2)
        self.assertEqual(res["approval_status"], "REJECTED")
        self.assertEqual(db.committed, 1)

        # Case 2: Concurrent IntegrityError during batch UPDATE falls back cleanly per-row
        def responder_race(sql: str, params):
            upper = sql.upper()
            if "UPDATE APP.SALES_SUBMISSIONS" in upper:
                if "updatable_ids" in (params or {}):
                    raise IntegrityError("UPDATE", params, Exception("uq_app_sales_sub_rejected_hash"))
                if (params or {}).get("record_id") == 11:
                    raise IntegrityError("UPDATE", params, Exception("uq_app_sales_sub_rejected_hash"))
                return _FakeExecuteResult(rows=[{"id": 10}])
            if "FROM APP.SALES_SUBMISSIONS" in upper and "APPROVAL_STATUS = 'PENDING'" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {"id": 10, "content_hash": "h-race-ok"},
                        {"id": 11, "content_hash": "h-race-conflict"},
                    ]
                )
            if "APPROVAL_STATUS = 'REJECTED'" in upper and "CONTENT_HASH = ANY" in upper:
                return _FakeExecuteResult(rows=[])
            return _FakeExecuteResult()

        db_race = _RecordingAsyncSession(responder=responder_race)
        res_race = await sales_service.bulk_update_approval_status(
            db=db_race,
            user_scope=UserScope(scope="executive", branch_id="ALL"),
            payload=BulkApprovalRequest(
                approval_status="REJECTED",
                approved_by="exec-reviewer",
                record_ids=[10, 11],
            ),
        )
        self.assertEqual(res_race["updated_count"], 1)
        self.assertEqual(res_race["skipped_conflict_count"], 1)
        self.assertEqual(db_race.rolled_back, 1)
        self.assertEqual(db_race.committed, 1)

    async def test_ingest_transaction_and_csv_trigger_pending_submission_notify(self):
        db = _RecordingAsyncSession()

        async def _override_get_db():
            yield db

        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app)
        op_headers = _auth_headers({"X-User-Scope": "operator", "X-Branch-Id": "Jakarta"})

        now = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
        with (
            patch.object(
                sales_service,
                "insert_transaction",
                new=AsyncMock(
                    return_value={
                        "id": 201,
                        "trx_id": "TRX-NEW-1",
                        "approval_status": "PENDING",
                        "ingested_at": now,
                    }
                ),
            ),
            patch.object(
                ingest_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div,
        ):
            res_ok = client.post(
                "/api/v1/ingest/transaction",
                headers=op_headers,
                json={
                    "trx_id": "TRX-NEW-1",
                    "tanggal": "2026-12-13",
                    "kota": "Jakarta",
                    "produk": "Kopi Arabika 250g",
                    "qty": 2,
                    "harga_satuan": 85000,
                    "kanal": "offline",
                },
            )
            self.assertEqual(res_ok.status_code, 201)
            mock_div.assert_awaited_once()
            self.assertEqual(mock_div.await_args.args[0], "pending_submission")
            self.assertEqual(mock_div.await_args.args[1]["mode"], "single")

        # Duplicate REJECTED skipped -> must NOT notify Finance
        with (
            patch.object(
                sales_service,
                "insert_transaction",
                new=AsyncMock(
                    return_value={
                        "id": 202,
                        "trx_id": "TRX-REJ-SKIP",
                        "approval_status": "REJECTED",
                        "ingested_at": now,
                    }
                ),
            ),
            patch.object(
                ingest_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div_skip,
        ):
            res_skip = client.post(
                "/api/v1/ingest/transaction",
                headers=op_headers,
                json={
                    "trx_id": "TRX-REJ-SKIP",
                    "tanggal": "2026-12-13",
                    "kota": "Jakarta",
                    "produk": "Kopi Arabika 250g",
                    "qty": 2,
                    "harga_satuan": 85000,
                    "kanal": "offline",
                },
            )
            self.assertEqual(res_skip.status_code, 201)
            mock_div_skip.assert_not_awaited()

        csv_body = b"trx_id,tanggal,kota,produk,qty,harga_satuan,kanal\nTRX-CSV-1,2026-12-13,Jakarta,Kopi Arabika 250g,3,85000,marketplace\n"
        with (
            patch.object(sales_service, "batch_insert_csv_rows", new=AsyncMock(return_value=(1, 0))),
            patch.object(
                ingest_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div_csv,
        ):
            res_csv = client.post(
                "/api/v1/ingest/csv",
                headers=op_headers,
                files={"file": ("sales.csv", csv_body, "text/csv")},
            )
            self.assertEqual(res_csv.status_code, 201)
            mock_div_csv.assert_awaited_once()
            self.assertEqual(mock_div_csv.await_args.args[0], "pending_submission")
            self.assertEqual(mock_div_csv.await_args.args[1]["mode"], "csv")
            self.assertEqual(mock_div_csv.await_args.args[1]["count"], 1)

        with (
            patch.object(sales_service, "batch_insert_csv_rows", new=AsyncMock(return_value=(0, 1))),
            patch.object(
                ingest_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div_csv_zero,
        ):
            res_csv_zero = client.post(
                "/api/v1/ingest/csv",
                headers=op_headers,
                files={"file": ("sales.csv", csv_body, "text/csv")},
            )
            self.assertEqual(res_csv_zero.status_code, 201)
            mock_div_csv_zero.assert_not_awaited()

    async def test_approval_single_and_bulk_trigger_approval_updated_notify(self):
        db = _RecordingAsyncSession()

        async def _override_get_db():
            yield db

        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app)
        spv_headers = _auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Jakarta"})

        with (
            patch.object(
                sales_service,
                "get_submission_branch",
                new=AsyncMock(return_value={"id": 301, "canonical_kota": "Jakarta"}),
            ),
            patch.object(
                sales_service,
                "update_approval_status",
                new=AsyncMock(
                    return_value={
                        "id": 301,
                        "trx_id": "TRX-301",
                        "approval_status": "APPROVED",
                        "approved_by": "spv-jkt",
                    }
                ),
            ),
            patch.object(
                approval_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div_single,
        ):
            res_single = client.patch(
                "/api/v1/approvals/301",
                headers=spv_headers,
                json={"approval_status": "APPROVED", "approved_by": "spv-jkt"},
            )
            self.assertEqual(res_single.status_code, 200)
            mock_div_single.assert_awaited_once()
            self.assertEqual(mock_div_single.await_args.args[0], "approval_updated")
            self.assertEqual(mock_div_single.await_args.args[1]["mode"], "single")

        with (
            patch.object(
                sales_service,
                "bulk_update_approval_status",
                new=AsyncMock(
                    return_value={
                        "updated_count": 3,
                        "skipped_conflict_count": 0,
                        "approval_status": "APPROVED",
                        "message": "3 transaction(s) marked as APPROVED.",
                    }
                ),
            ),
            patch.object(
                approval_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div_bulk,
        ):
            res_bulk = client.patch(
                "/api/v1/approvals/bulk",
                headers=spv_headers,
                json={
                    "approval_status": "APPROVED",
                    "approved_by": "spv-jkt",
                    "apply_to_all_pending": True,
                },
            )
            self.assertEqual(res_bulk.status_code, 200)
            mock_div_bulk.assert_awaited_once()
            self.assertEqual(mock_div_bulk.await_args.args[0], "approval_updated")
            self.assertEqual(mock_div_bulk.await_args.args[1]["mode"], "bulk")
            self.assertEqual(mock_div_bulk.await_args.args[1]["updated_count"], 3)

        with (
            patch.object(
                sales_service,
                "bulk_update_approval_status",
                new=AsyncMock(
                    return_value={
                        "updated_count": 0,
                        "skipped_conflict_count": 0,
                        "approval_status": "APPROVED",
                        "message": "0 pending transaction(s) matched.",
                    }
                ),
            ),
            patch.object(
                approval_router,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div_bulk_zero,
        ):
            res_bulk_zero = client.patch(
                "/api/v1/approvals/bulk",
                headers=spv_headers,
                json={
                    "approval_status": "APPROVED",
                    "approved_by": "spv-jkt",
                    "apply_to_all_pending": True,
                },
            )
            self.assertEqual(res_bulk_zero.status_code, 200)
            mock_div_bulk_zero.assert_not_awaited()

    async def test_dashboard_endpoint_kanal_validation_and_extras_serialization(self):
        def responder(sql: str, params=None):
            upper = sql.upper()
            if "FROM MART.EXECUTIVE_KPI" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": 1,
                            "total_omzet": 2515574000,
                            "total_unit": 48865,
                            "total_transaksi": 2389,
                            "avg_order_value": 1052982,
                            "jumlah_kota": 5,
                            "jumlah_produk": 8,
                            "periode_awal": date(2026, 9, 16),
                            "periode_akhir": date(2026, 12, 16),
                            "updated_at": datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
                        }
                    ]
                )
            if "FROM MART.CHANNEL_SALES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {"kanal": "marketplace", "total_transaksi": 820, "total_unit": 16684, "total_omzet": 862879000, "kontribusi_persen": 34.3},
                        {"kanal": "toko", "total_transaksi": 791, "total_unit": 16313, "total_omzet": 846198000, "kontribusi_persen": 33.64},
                        {"kanal": "web", "total_transaksi": 778, "total_unit": 15868, "total_omzet": 806497000, "kontribusi_persen": 32.06},
                    ]
                )
            if "FROM MART.GOLD_OMZET_KANAL_HARIAN" in upper:
                is_web = (params or {}).get("active_kanal") == "web"
                if "AS PERIOD_START" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "period_start": date(2026, 9, 14),
                                "toko": 80716000,
                                "marketplace": 78084000,
                                "web": 70771000,
                                "total": 229571000,
                            }
                        ]
                    )
                if "GROUP BY KANAL" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {"kanal": "marketplace", "total_transaksi": 820, "total_unit": 16684, "total_omzet": 862879000},
                            {"kanal": "toko", "total_transaksi": 791, "total_unit": 16313, "total_omzet": 846198000},
                            {"kanal": "web", "total_transaksi": 778, "total_unit": 15868, "total_omzet": 806497000},
                        ]
                    )
                if "GROUP BY KOTA" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {"kota": "Jakarta", "total_transaksi": 170 if is_web else 500, "total_unit": 5300 if is_web else 12000, "total_omzet": 276647000 if is_web else 620000000}
                        ]
                    )
                if "GROUP BY PRODUK" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {"produk": "Kopi Arabika 250g", "total_transaksi": 84, "total_unit": 1665, "total_omzet": 141525000}
                        ]
                    )
                if "GROUP BY TANGGAL, KOTA, PRODUK" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {"tanggal": date(2026, 12, 16), "kota": "Jakarta", "produk": "Kopi Arabika 250g", "unit": 10, "omzet": 850000}
                        ]
                    )
                return _FakeExecuteResult(
                    rows=[
                        {
                            "total_transaksi": 778 if is_web else 2389,
                            "total_unit": 15868 if is_web else 48865,
                            "total_omzet": 806497000 if is_web else 2515574000,
                        }
                    ]
                )
            if "FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "SBY-CLD",
                            "name": "Cold Brew Botol 250ml",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "category": "Siap Minum",
                            "stock": 4,
                            "price": 28000,
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)

        async def _override_get_db():
            yield db

        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app)
        exec_headers = _auth_headers({"X-User-Scope": "executive", "X-Branch-Id": "ALL"})

        bad_res = client.get("/api/v1/dashboard/executive?kanal=invalid_ch", headers=exec_headers)
        self.assertEqual(bad_res.status_code, 400)

        ok_res = client.get("/api/v1/dashboard/executive", headers=exec_headers)
        self.assertEqual(ok_res.status_code, 200, ok_res.text)
        body = ok_res.json()
        self.assertEqual(body["avg_order_value"], 1052982.0)
        self.assertEqual(len(body["channel_summary"]), 3)
        self.assertEqual(body["channel_summary"][0]["kanal"], "marketplace")
        self.assertEqual(body["channel_summary"][0]["kontribusi_persen"], 34.3)
        self.assertEqual(body["channel_trend"][0]["label"], "14 Sep")
        self.assertEqual(body["low_stock_alerts"][0]["id"], "SBY-CLD")
        self.assertIsNone(body["active_kanal"])

        kanal_res = client.get("/api/v1/dashboard/executive?kanal=WEB", headers=exec_headers)
        self.assertEqual(kanal_res.status_code, 200, kanal_res.text)
        k_body = kanal_res.json()
        self.assertEqual(k_body["active_kanal"], "web")
        self.assertEqual(k_body["total_omzet"], 806497000.0)
        self.assertEqual(k_body["total_transaksi"], 778)
        self.assertEqual(k_body["avg_order_value"], round(806497000.0 / 778, 2))
        self.assertEqual(k_body["regional_performance"][0]["kota"], "Jakarta")
        self.assertEqual(k_body["product_performance"][0]["produk"], "Kopi Arabika 250g")

        executed_sql = "\n".join(s.upper() for s, _ in db.executed)
        self.assertIn("MART.CHANNEL_SALES", executed_sql)
        self.assertIn("MART.GOLD_OMZET_KANAL_HARIAN", executed_sql)
        self.assertNotIn("APP.SALES_SUBMISSIONS", executed_sql)
        self.assertNotIn("APP.REF_KOTA", executed_sql)


if __name__ == "__main__":
    unittest.main()
