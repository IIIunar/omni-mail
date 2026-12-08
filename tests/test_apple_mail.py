"""Comprehensive unit tests for macOS Apple Mail (Mail.app) JXA integration."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from omni_mail import apple_mail as am
from omni_mail.apple_mail import (
    AUTOMATION_PERMISSION_MSG,
    NON_MACOS_ERROR_MSG,
    SECURITY_NOTICE,
    AppleMailClient,
    AppleMailError,
    AppleMailNotRunningError,
    AppleMailPermissionError,
)


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(
        args=["osascript", "-l", "JavaScript"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def _ok_json(data: Dict[str, Any]) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False)


def _err_json(error_type: str, error: str, **extra: Any) -> str:
    payload: Dict[str, Any] = {"ok": False, "error_type": error_type, "error": error}
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


class TestAppleMailGuardrails(unittest.TestCase):
    def setUp(self) -> None:
        self.client = AppleMailClient(timeout=15)

    def test_non_macos_raises_clear_runtime_error(self) -> None:
        with mock.patch.object(sys, "platform", "linux"):
            with mock.patch("omni_mail.apple_mail.subprocess.run") as mock_run:
                with self.assertRaises(RuntimeError) as ctx:
                    self.client.list_accounts()
                self.assertEqual(str(ctx.exception), NON_MACOS_ERROR_MSG)

                with self.assertRaises(RuntimeError) as ctx2:
                    self.client.list_folders()
                self.assertEqual(str(ctx2.exception), NON_MACOS_ERROR_MSG)

                with self.assertRaises(RuntimeError) as ctx3:
                    self.client.list_messages()
                self.assertEqual(str(ctx3.exception), NON_MACOS_ERROR_MSG)

                with self.assertRaises(RuntimeError) as ctx4:
                    self.client.search_messages(query="hello")
                self.assertEqual(str(ctx4.exception), NON_MACOS_ERROR_MSG)

                with self.assertRaises(RuntimeError) as ctx5:
                    self.client.read_message("100")
                self.assertEqual(str(ctx5.exception), NON_MACOS_ERROR_MSG)

                with self.assertRaises(RuntimeError) as ctx6:
                    self.client.save_attachment("100", "a.pdf", "/tmp")
                self.assertEqual(str(ctx6.exception), NON_MACOS_ERROR_MSG)

                with self.assertRaises(RuntimeError) as ctx7:
                    self.client.create_draft(["a@example.com"], "Hi", "Body")
                self.assertEqual(str(ctx7.exception), NON_MACOS_ERROR_MSG)

                # status() returns clean diagnostic dict without calling osascript
                st = self.client.status()
                self.assertFalse(st["available"])
                self.assertFalse(st["is_macos"])
                self.assertEqual(st["platform"], "linux")
                self.assertEqual(st["error"], NON_MACOS_ERROR_MSG)
                mock_run.assert_not_called()

    def test_automation_permission_1743_from_stderr(self) -> None:
        err_proc = _completed(
            stdout="",
            stderr="execution error: Error: Not authorized to send Apple events to Mail. (-1743)\n",
            returncode=1,
        )
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=err_proc
        ):
            with self.assertRaises(AppleMailPermissionError) as ctx:
                self.client.list_accounts()
            self.assertIsInstance(ctx.exception, PermissionError)
            self.assertIn("System Settings -> Privacy & Security -> Automation", str(ctx.exception))
            self.assertIn("-1743", str(ctx.exception))

            st = self.client.status()
            self.assertFalse(st["available"])
            self.assertTrue(st["is_macos"])
            self.assertFalse(st["permission_granted"])
            self.assertEqual(st["error_code"], -1743)
            self.assertIn("System Settings -> Privacy & Security -> Automation", st["error"])

    def test_automation_permission_1743_from_localized_jxa_envelope(self) -> None:
        localized = _completed(
            stdout=_err_json(
                "permission_denied",
                "Error: 未被授权向 Mail 发送 Apple 事件。 (-1743)",
                error_code=-1743,
            )
        )
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=localized
        ):
            with self.assertRaises(AppleMailPermissionError) as ctx:
                self.client.list_messages()
            self.assertIn("System Settings -> Privacy & Security -> Automation", str(ctx.exception))

    def test_mail_not_running_handled_gracefully(self) -> None:
        status_proc = _completed(
            stdout=_ok_json(
                {
                    "mail_running": False,
                    "permission_granted": None,
                    "account_count": 0,
                    "total_unread": 0,
                    "accounts": [],
                }
            )
        )
        not_running_proc = _completed(stdout=_err_json("not_running", "Apple Mail is not running."))
        with mock.patch.object(sys, "platform", "darwin"):
            with mock.patch("omni_mail.apple_mail.subprocess.run", return_value=status_proc):
                st = self.client.status()
                self.assertFalse(st["available"])
                self.assertTrue(st["is_macos"])
                self.assertFalse(st["mail_running"])
                self.assertEqual(st["account_count"], 0)
                self.assertEqual(st["total_unread"], 0)
                self.assertIn("not currently running", st["message"])

            with mock.patch("omni_mail.apple_mail.subprocess.run", return_value=not_running_proc):
                with self.assertRaises(AppleMailNotRunningError) as ctx:
                    self.client.list_accounts()
                self.assertIn("not running", str(ctx.exception).lower())

    def test_ipc_blocked_600_handled_gracefully_in_status(self) -> None:
        ipc_proc = _completed(
            stdout=_err_json(
                "ipc_unavailable",
                "Error: 应用程序没有运行。 (-600)",
                error_code=-600,
                mail_running=True,
            )
        )
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=ipc_proc
        ):
            st = self.client.status()
            self.assertFalse(st["available"])
            self.assertTrue(st["mail_running"])
            self.assertFalse(st["permission_granted"])
            self.assertEqual(st["error_code"], -600)
            self.assertIn("System Settings -> Privacy & Security -> Automation", st["error"])

    def test_timeout_raises_apple_mail_error(self) -> None:
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["osascript"], timeout=15),
        ):
            with self.assertRaises(AppleMailError) as ctx:
                self.client.list_accounts()
            self.assertIn("timed out", str(ctx.exception))


class TestAppleMailClientMethods(unittest.TestCase):
    def setUp(self) -> None:
        self.client = AppleMailClient(timeout=20)

    def _assert_argv_invocation(self, mock_run: mock.MagicMock) -> Dict[str, Any]:
        mock_run.assert_called_once()
        cmd = mock_run.call_args.args[0]
        self.assertEqual(cmd[0], "osascript")
        self.assertEqual(cmd[1:4], ["-l", "JavaScript", "-e"])
        self.assertEqual(cmd[5], "--")
        self.assertEqual(len(cmd), 7)
        # Ensure shell is never True
        self.assertFalse(mock_run.call_args.kwargs.get("shell", False))
        return json.loads(cmd[6])

    def test_status_healthy_and_zero_accounts(self) -> None:
        healthy = _completed(
            stdout=_ok_json(
                {
                    "mail_running": True,
                    "permission_granted": True,
                    "account_count": 2,
                    "total_unread": 7,
                    "accounts": ["iCloud", "Work"],
                }
            )
        )
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=healthy
        ) as mock_run:
            res = self.client.status()
            self._assert_argv_invocation(mock_run)
            self.assertTrue(res["available"])
            self.assertTrue(res["is_macos"])
            self.assertTrue(res["mail_running"])
            self.assertTrue(res["permission_granted"])
            self.assertEqual(res["account_count"], 2)
            self.assertEqual(res["total_unread"], 7)
            self.assertEqual(res["accounts"], ["iCloud", "Work"])

        empty = _completed(
            stdout=_ok_json(
                {
                    "mail_running": True,
                    "permission_granted": True,
                    "account_count": 0,
                    "total_unread": 0,
                    "accounts": [],
                }
            )
        )
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=empty
        ):
            res = self.client.status()
            self.assertTrue(res["available"])
            self.assertEqual(res["account_count"], 0)
            self.assertIn("no accounts", res["note"].lower())

    def test_list_accounts(self) -> None:
        payload = {
            "count": 2,
            "accounts": [
                {
                    "name": "iCloud",
                    "full_name": "Alice Chen",
                    "email_addresses": ["alice@icloud.com"],
                    "enabled": True,
                    "mailbox_count": 6,
                },
                {
                    "name": "CUHK",
                    "full_name": "Alice Chen",
                    "email_addresses": ["alice@link.cuhk.edu.hk"],
                    "enabled": True,
                    "mailbox_count": 12,
                },
            ],
        }
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=_completed(stdout=_ok_json(payload))
        ) as mock_run:
            res = self.client.list_accounts()
            args = self._assert_argv_invocation(mock_run)
            self.assertFalse(args["allow_launch"])
            self.assertEqual(res["count"], 2)
            self.assertEqual(res["accounts"][0]["name"], "iCloud")
            self.assertEqual(res["accounts"][1]["mailbox_count"], 12)

    def test_list_folders(self) -> None:
        payload = {
            "account": "iCloud",
            "count": 2,
            "folders": [
                {"account": "iCloud", "name": "INBOX", "total_count": 120, "unread_count": 4},
                {"account": "iCloud", "name": "Sent Messages", "total_count": 88, "unread_count": 0},
            ],
        }
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=_completed(stdout=_ok_json(payload))
        ) as mock_run:
            res = self.client.list_folders(account="iCloud")
            args = self._assert_argv_invocation(mock_run)
            self.assertEqual(args["account"], "iCloud")
            self.assertEqual(res["count"], 2)
            self.assertEqual(res["folders"][0]["unread_count"], 4)

    def test_list_messages(self) -> None:
        payload = {
            "account": "iCloud",
            "mailbox": "INBOX",
            "unread_only": True,
            "total_messages": 500,
            "matching_count": 3,
            "returned_count": 2,
            "messages": [
                {
                    "id": 9002,
                    "message_id": "<msg2@example.com>",
                    "account": "iCloud",
                    "mailbox": "INBOX",
                    "subject": "会议通知",
                    "sender": "Bob <bob@example.com>",
                    "date_received": "2026-12-08T10:00:00.000Z",
                    "unread": True,
                    "flagged": False,
                    "body": "下午三点开会",
                },
                {
                    "id": 9001,
                    "message_id": "<msg1@example.com>",
                    "account": "iCloud",
                    "mailbox": "INBOX",
                    "subject": "Weekly Sync",
                    "sender": "Carol <carol@example.com>",
                    "date_received": "2026-12-07T09:00:00.000Z",
                    "unread": True,
                    "flagged": True,
                    "body": "Agenda attached.",
                },
            ],
        }
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=_completed(stdout=_ok_json(payload))
        ) as mock_run:
            res = self.client.list_messages(
                account="iCloud",
                mailbox="INBOX",
                limit=10,
                unread_only=True,
                include_body=True,
                max_body_chars=250,
            )
            args = self._assert_argv_invocation(mock_run)
            self.assertEqual(args["account"], "iCloud")
            self.assertEqual(args["mailbox"], "INBOX")
            self.assertEqual(args["limit"], 10)
            self.assertTrue(args["unread_only"])
            self.assertTrue(args["include_body"])
            self.assertEqual(args["max_body_chars"], 250)

            self.assertEqual(res["returned_count"], 2)
            self.assertEqual(res["total_messages"], 500)
            self.assertEqual(res["messages"][0]["id"], 9002)
            self.assertEqual(res["_security_notice"], SECURITY_NOTICE)

        # Verify batch property fetch calls exist in JXA script & readStatus is never mutated
        self.assertIn("mb.messages.id()", am._SCRIPT_LIST_MESSAGES)
        self.assertIn("mb.messages.subject()", am._SCRIPT_LIST_MESSAGES)
        self.assertIn("mb.messages.sender()", am._SCRIPT_LIST_MESSAGES)
        self.assertIn("mb.messages.dateReceived()", am._SCRIPT_LIST_MESSAGES)
        self.assertIn("mb.messages.readStatus()", am._SCRIPT_LIST_MESSAGES)
        self.assertIn("mb.messages.flaggedStatus()", am._SCRIPT_LIST_MESSAGES)
        self.assertNotIn("readStatus =", am._SCRIPT_LIST_MESSAGES)

    def test_search_messages_unicode_cjk(self) -> None:
        payload = {
            "query": "报销发票",
            "sender": "finance",
            "subject": "Q4",
            "account": None,
            "mailbox": None,
            "unread_only": False,
            "scanned_mailboxes": 4,
            "returned_count": 1,
            "messages": [
                {
                    "id": 777,
                    "message_id": "<inv-777@corp.cn>",
                    "account": "Work",
                    "mailbox": "INBOX",
                    "subject": "Q4 报销发票审批通过",
                    "sender": "Finance <finance@corp.cn>",
                    "date_received": "2026-12-08T08:00:00.000Z",
                    "unread": False,
                    "flagged": False,
                    "body": "您的报销发票已处理完毕。",
                }
            ],
        }
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=_completed(stdout=_ok_json(payload))
        ) as mock_run:
            res = self.client.search_messages(
                query="报销发票",
                sender="finance",
                subject="Q4",
                limit=25,
                max_body_chars=300,
            )
            args = self._assert_argv_invocation(mock_run)
            self.assertEqual(args["query"], "报销发票")
            self.assertEqual(args["sender"], "finance")
            self.assertEqual(args["subject"], "Q4")
            self.assertEqual(args["limit"], 25)
            self.assertEqual(res["returned_count"], 1)
            self.assertEqual(res["messages"][0]["id"], 777)
            self.assertEqual(res["_security_notice"], SECURITY_NOTICE)

    def test_read_message_numeric_and_rfc_id(self) -> None:
        payload = {
            "id": 4242,
            "message_id": "<unique-4242@example.com>",
            "account": "iCloud",
            "mailbox": "INBOX",
            "subject": "Contract Review",
            "sender": "Legal <legal@example.com>",
            "reply_to": "legal@example.com",
            "to": ["Alice <alice@icloud.com>"],
            "cc": ["Bob <bob@example.com>"],
            "date_received": "2026-12-08T06:00:00.000Z",
            "date_sent": "2026-12-08T05:59:00.000Z",
            "unread": True,
            "flagged": False,
            "body": "Please review the attached PDF.",
            "body_truncated": False,
            "attachments": [
                {
                    "name": "contract.pdf",
                    "mime_type": "application/pdf",
                    "size_bytes": 24576,
                    "downloaded": True,
                }
            ],
        }
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=_completed(stdout=_ok_json(payload))
        ) as mock_run:
            res = self.client.read_message(
                message_id="<unique-4242@example.com>",
                account="iCloud",
                mailbox="INBOX",
                max_body_chars=4000,
            )
            args = self._assert_argv_invocation(mock_run)
            self.assertEqual(args["message_id"], "<unique-4242@example.com>")
            self.assertEqual(res["id"], 4242)
            self.assertEqual(res["to"], ["Alice <alice@icloud.com>"])
            self.assertEqual(res["cc"], ["Bob <bob@example.com>"])
            self.assertTrue(res["unread"])
            self.assertEqual(len(res["attachments"]), 1)
            self.assertEqual(res["attachments"][0]["mime_type"], "application/pdf")
            self.assertEqual(res["_security_notice"], SECURITY_NOTICE)

        # Missing message raises LookupError
        not_found = _completed(stdout=_err_json("message_not_found", "Message '999999' not found."))
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=not_found
        ):
            with self.assertRaises(LookupError):
                self.client.read_message("999999")

    def test_save_attachment_success_and_path_traversal_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "downloads"

            # Path traversal payloads MUST be rejected BEFORE calling osascript
            malicious_filenames = [
                "../evil.sh",
                "../../etc/passwd",
                "/etc/passwd",
                "nested/file.pdf",
                "nested\\file.pdf",
                "..",
                ".",
                "",
                "   ",
                "bad\x00name.pdf",
            ]
            with mock.patch.object(sys, "platform", "darwin"), mock.patch(
                "omni_mail.apple_mail.subprocess.run"
            ) as mock_run:
                for bad_name in malicious_filenames:
                    with self.assertRaises(ValueError, msg=f"Should reject {bad_name!r}"):
                        self.client.save_attachment("4242", bad_name, str(out_dir))
                mock_run.assert_not_called()
                self.assertFalse(out_dir.exists())

            # Existing symlink escaping output_dir must also be rejected
            out_dir.mkdir(parents=True, exist_ok=True)
            outside = Path(tmpdir) / "outside.txt"
            outside.write_text("sensitive", encoding="utf-8")
            link_path = out_dir / "escape.txt"
            link_path.symlink_to(outside)
            with mock.patch.object(sys, "platform", "darwin"), mock.patch(
                "omni_mail.apple_mail.subprocess.run"
            ) as mock_run:
                with self.assertRaises(ValueError):
                    self.client.save_attachment("4242", "escape.txt", str(out_dir))
                mock_run.assert_not_called()

            # Legitimate filename succeeds and passes resolved dest_path strictly inside out_dir
            expected_dest = (out_dir.resolve() / "contract.pdf").resolve()

            def fake_save_run(cmd: List[str], **_kwargs: Any) -> subprocess.CompletedProcess:
                args = json.loads(cmd[6])
                self.assertEqual(args["filename"], "contract.pdf")
                self.assertEqual(args["dest_path"], str(expected_dest))
                expected_dest.write_bytes(b"%PDF-1.7 sample bytes")
                return _completed(
                    stdout=_ok_json(
                        {
                            "status": "saved",
                            "id": 4242,
                            "message_id": "<unique-4242@example.com>",
                            "account": "iCloud",
                            "mailbox": "INBOX",
                            "filename": "contract.pdf",
                            "mime_type": "application/pdf",
                            "size_bytes": 21,
                            "saved_path": str(expected_dest),
                        }
                    )
                )

            with mock.patch.object(sys, "platform", "darwin"), mock.patch(
                "omni_mail.apple_mail.subprocess.run", side_effect=fake_save_run
            ) as mock_run:
                res = self.client.save_attachment("4242", "contract.pdf", str(out_dir))
                mock_run.assert_called_once()
                self.assertEqual(res["status"], "saved")
                self.assertEqual(res["filename"], "contract.pdf")
                self.assertEqual(res["saved_path"], str(expected_dest))
                self.assertEqual(res["size_bytes"], len(b"%PDF-1.7 sample bytes"))
                self.assertEqual(Path(res["saved_path"]).parent, out_dir.resolve())

    def test_create_draft_never_sends(self) -> None:
        # Static safety invariant: .send( must NEVER exist in _SCRIPT_CREATE_DRAFT
        self.assertNotIn(".send(", am._SCRIPT_CREATE_DRAFT)

        payload = {
            "status": "draft_created",
            "sent": False,
            "draft_id": 555,
            "visible": True,
        }
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run", return_value=_completed(stdout=_ok_json(payload))
        ) as mock_run:
            res = self.client.create_draft(
                to=["Alice <alice@example.com>", "bob@example.com"],
                subject="Project Proposal",
                body="Hello team,\nPlease find our draft.",
                cc=["manager@example.com"],
                bcc=["audit@example.com"],
                sender="me@icloud.com",
                visible=True,
            )
            args = self._assert_argv_invocation(mock_run)
            self.assertEqual(
                args["to"],
                [
                    {"address": "alice@example.com", "name": "Alice"},
                    {"address": "bob@example.com"},
                ],
            )
            self.assertEqual(args["cc"], [{"address": "manager@example.com"}])
            self.assertEqual(args["bcc"], [{"address": "audit@example.com"}])
            self.assertEqual(args["sender"], "me@icloud.com")
            self.assertTrue(args["visible"])

            self.assertEqual(res["status"], "draft_created")
            self.assertFalse(res["sent"])
            self.assertEqual(res["draft_id"], 555)
            self.assertEqual(res["to"], ["Alice <alice@example.com>", "bob@example.com"])

        # Empty 'to' or control characters in recipients are rejected
        with mock.patch.object(sys, "platform", "darwin"):
            with self.assertRaises(ValueError):
                self.client.create_draft(to=[], subject="Subj", body="Body")
            with self.assertRaises(ValueError):
                self.client.create_draft(to=["evil@example.com\nBcc: spy@evil.com"], subject="Subj", body="Body")

    def test_zero_script_injection_via_argv_json(self) -> None:
        """Malicious quotes, backticks, newlines, and shell metacharacters MUST stay strictly inside argv JSON."""
        evil_query = '"; Application("Terminal").doScript("rm -rf /"); //\n`$(whoami)`\'\\</script>'
        evil_account = "acc'\"\n; throw new Error('injected');"
        evil_body = "Line1\n'); Mail.outgoingMessages[0].send(); //\r\n\"`$(id)`"

        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run",
            return_value=_completed(
                stdout=_ok_json(
                    {
                        "query": evil_query,
                        "sender": evil_query,
                        "subject": evil_query,
                        "account": evil_account,
                        "mailbox": None,
                        "unread_only": False,
                        "scanned_mailboxes": 0,
                        "returned_count": 0,
                        "messages": [],
                    }
                )
            ),
        ) as mock_run:
            self.client.search_messages(
                query=evil_query,
                sender=evil_query,
                subject=evil_query,
                account=evil_account,
            )
            cmd = mock_run.call_args.args[0]
            script_source = cmd[4]
            self.assertEqual(cmd[5], "--")
            # Script source MUST be the exact static constant with zero interpolation
            self.assertEqual(script_source, am._SCRIPT_SEARCH_MESSAGES)
            self.assertNotIn(evil_query, script_source)
            self.assertNotIn(evil_account, script_source)
            # Arguments round-trip cleanly as JSON via argv
            parsed = json.loads(cmd[6])
            self.assertEqual(parsed["query"], evil_query)
            self.assertEqual(parsed["account"], evil_account)

        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "omni_mail.apple_mail.subprocess.run",
            return_value=_completed(
                stdout=_ok_json({"status": "draft_created", "sent": False, "draft_id": 1, "visible": False})
            ),
        ) as mock_run:
            self.client.create_draft(
                to=["safe@example.com"],
                subject=evil_query,
                body=evil_body,
                visible=False,
            )
            cmd = mock_run.call_args.args[0]
            self.assertEqual(cmd[4], am._SCRIPT_CREATE_DRAFT)
            self.assertEqual(cmd[5], "--")
            self.assertNotIn(evil_body, cmd[4])
            parsed = json.loads(cmd[6])
            self.assertEqual(parsed["subject"], evil_query)
            self.assertEqual(parsed["body"], evil_body)


@unittest.skipUnless(sys.platform == "darwin", "Real JavaScriptCore JXA harness runs on macOS")
class TestAppleMailJXAScriptsInJSC(unittest.TestCase):
    """Execute the actual JXA scripts inside osascript -l JavaScript with an in-memory mock Mail app."""

    MOCK_HARNESS = r"""
    const __state = {
      running: true,
      permissionDenied: false,
      savedAttachments: [],
      createdDrafts: [],
      sendCalled: false,
      readStatusMutated: false
    };

    function __mockPath(p) { return { __path: String(p) }; }

    function makeMessage(spec) {
      const m = {
        _spec: spec,
        id: () => spec.id,
        messageId: () => spec.messageId,
        subject: () => spec.subject,
        sender: () => spec.sender,
        replyTo: () => spec.replyTo || "",
        dateReceived: () => new Date(spec.dateReceived),
        dateSent: () => new Date(spec.dateSent || spec.dateReceived),
        readStatus: function(val) {
          if (arguments.length > 0) __state.readStatusMutated = true;
          return spec.readStatus;
        },
        flaggedStatus: () => Boolean(spec.flaggedStatus),
        content: () => spec.content || "",
        toRecipients: Object.assign([], {
          name: () => (spec.to || []).map(r => r.name || ""),
          address: () => (spec.to || []).map(r => r.address || "")
        }),
        ccRecipients: Object.assign([], {
          name: () => (spec.cc || []).map(r => r.name || ""),
          address: () => (spec.cc || []).map(r => r.address || "")
        }),
        mailAttachments: () => (spec.attachments || []).map(a => ({
          name: () => a.name,
          mimeType: () => a.mimeType,
          fileSize: () => a.fileSize,
          downloaded: () => Boolean(a.downloaded),
          save: (opts) => { __state.savedAttachments.push({ name: a.name, dest: opts["in"].__path }); }
        }))
      };
      Object.defineProperty(m.toRecipients, "length", { value: (spec.to || []).length });
      Object.defineProperty(m.ccRecipients, "length", { value: (spec.cc || []).length });
      return m;
    }

    function makeMailbox(name, msgSpecs, children) {
      const msgs = msgSpecs.map(makeMessage);
      const coll = msgs.slice();
      coll.id = () => msgs.map(m => m.id());
      coll.messageId = () => msgs.map(m => m.messageId());
      coll.subject = () => msgs.map(m => m.subject());
      coll.sender = () => msgs.map(m => m.sender());
      coll.dateReceived = () => msgs.map(m => m.dateReceived());
      coll.readStatus = () => msgs.map(m => m.readStatus());
      coll.flaggedStatus = () => msgs.map(m => m.flaggedStatus());
      coll.byId = (id) => msgs.find(m => m.id() === id) || null;
      return {
        name: () => name,
        unreadCount: () => msgs.filter(m => !m.readStatus()).length,
        mailboxes: () => children || [],
        messages: coll
      };
    }

    const __inbox1 = makeMailbox("INBOX", [
      {
        id: 101,
        messageId: "<old@icloud.com>",
        subject: "Old Newsletter",
        sender: "News <news@site.com>",
        dateReceived: "2026-12-01T08:00:00Z",
        readStatus: true,
        flaggedStatus: false,
        content: "Older content with keyword 预算审批 inside body.",
        to: [{ name: "Alice", address: "alice@icloud.com" }],
        cc: []
      },
      {
        id: 103,
        messageId: "<newest@icloud.com>",
        subject: "Q4 报销单更新",
        sender: "Bob <bob@corp.cn>",
        dateReceived: "2026-12-08T12:00:00Z",
        readStatus: false,
        flaggedStatus: true,
        content: "请查收附件中的报销 PDF。",
        to: [{ name: "Alice", address: "alice@icloud.com" }],
        cc: [{ name: "Carol", address: "carol@corp.cn" }],
        attachments: [{ name: "invoice.pdf", mimeType: "application/pdf", fileSize: 1024, downloaded: true }]
      }
    ], []);

    const __inbox2 = makeMailbox("INBOX", [
      {
        id: 202,
        messageId: "<mid@work.com>",
        subject: "Project Alpha Kickoff",
        sender: "Lead <lead@work.com>",
        dateReceived: "2026-12-05T15:30:00Z",
        readStatus: false,
        flaggedStatus: false,
        content: "Welcome to Project Alpha."
      }
    ], []);

    const __accounts = [
      {
        name: () => "iCloud",
        fullName: () => "Alice Chen",
        emailAddresses: () => ["alice@icloud.com"],
        enabled: () => true,
        mailboxes: () => [__inbox1]
      },
      {
        name: () => "Work",
        fullName: () => "Alice Work",
        emailAddresses: () => ["alice@work.com"],
        enabled: () => true,
        mailboxes: () => [__inbox2]
      }
    ];

    function __mockApp(appName) {
      return {
        running: () => __state.running,
        launch: () => { __state.running = true; },
        accounts: () => {
          if (__state.permissionDenied) {
            const e = new Error("未被授权向 Mail 发送 Apple 事件。");
            e.errorNumber = -1743;
            throw e;
          }
          return __accounts;
        },
        inbox: {
          unreadCount: () => 2
        },
        OutgoingMessage: (props) => ({
          _props: props,
          id: () => 888,
          toRecipients: [],
          ccRecipients: [],
          bccRecipients: [],
          save: () => { /* draft saved */ },
          send: () => { __state.sendCalled = true; }
        }),
        ToRecipient: (r) => r,
        CcRecipient: (r) => r,
        BccRecipient: (r) => r,
        outgoingMessages: __state.createdDrafts
      };
    }
    """

    def _run_mocked_jxa(self, script: str, payload: Dict[str, Any], extra_setup: str = "") -> Dict[str, Any]:
        wrapped = (
            "function run(argv) {\n"
            + self.MOCK_HARNESS
            + "\n"
            + extra_setup
            + "\nconst __raw = (function(Application, Path) {\n"
            + script
            + "\nreturn run(argv);\n"
            + "})(__mockApp, __mockPath);\n"
            + "const __parsed = JSON.parse(__raw);\n"
            + "__parsed.__meta = {\n"
            + "  sendCalled: __state.sendCalled,\n"
            + "  readStatusMutated: __state.readStatusMutated,\n"
            + "  savedAttachments: __state.savedAttachments,\n"
            + "  draftCount: __state.createdDrafts.length\n"
            + "};\n"
            + "return JSON.stringify(__parsed);\n"
            + "}\n"
        )
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", wrapped, "--", json.dumps(payload, ensure_ascii=False)],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return json.loads(proc.stdout.strip())

    def test_jxa_list_messages_newest_first_and_unread_filter(self) -> None:
        env = self._run_mocked_jxa(
            am._SCRIPT_LIST_MESSAGES,
            {"account": None, "mailbox": "INBOX", "limit": 2, "unread_only": False, "include_body": True, "max_body_chars": 50},
        )
        self.assertTrue(env["ok"])
        self.assertFalse(env["__meta"]["readStatusMutated"])
        msgs = env["data"]["messages"]
        self.assertEqual(len(msgs), 2)
        # Sorted newest-first across both accounts: 103 (Dec 8) then 202 (Dec 5)
        self.assertEqual([m["id"] for m in msgs], [103, 202])
        self.assertTrue(msgs[0]["unread"])
        self.assertIn("报销 PDF", msgs[0]["body"])

    def test_jxa_search_unicode_cjk_header_and_body(self) -> None:
        # CJK body match in older message
        env = self._run_mocked_jxa(
            am._SCRIPT_SEARCH_MESSAGES,
            {"query": "预算审批", "sender": "", "subject": "", "account": None, "mailbox": None, "unread_only": False, "limit": 10, "max_body_chars": 200},
        )
        self.assertTrue(env["ok"])
        self.assertFalse(env["__meta"]["readStatusMutated"])
        self.assertEqual(env["data"]["returned_count"], 1)
        self.assertEqual(env["data"]["messages"][0]["id"], 101)

        # Case-insensitive English match across accounts
        env2 = self._run_mocked_jxa(
            am._SCRIPT_SEARCH_MESSAGES,
            {"query": "project alpha", "sender": "", "subject": "", "account": "alice@work.com", "mailbox": None, "unread_only": True, "limit": 10, "max_body_chars": 200},
        )
        self.assertTrue(env2["ok"])
        self.assertFalse(env2["__meta"]["readStatusMutated"])
        self.assertEqual(env2["data"]["returned_count"], 1)
        self.assertEqual(env2["data"]["messages"][0]["id"], 202)

    def test_jxa_read_message_numeric_and_rfc_id(self) -> None:
        # Lookup by RFC Message-ID without angle brackets
        env = self._run_mocked_jxa(
            am._SCRIPT_READ_MESSAGE,
            {"message_id": "newest@icloud.com", "account": None, "mailbox": None, "max_body_chars": 500},
        )
        self.assertTrue(env["ok"])
        self.assertFalse(env["__meta"]["readStatusMutated"])
        d = env["data"]
        self.assertEqual(d["id"], 103)
        self.assertEqual(d["to"], ["Alice <alice@icloud.com>"])
        self.assertEqual(d["cc"], ["Carol <carol@corp.cn>"])
        self.assertEqual(len(d["attachments"]), 1)
        self.assertEqual(d["attachments"][0]["name"], "invoice.pdf")
        self.assertEqual(d["attachments"][0]["mime_type"], "application/pdf")

    def test_jxa_save_attachment_and_create_draft(self) -> None:
        env_save = self._run_mocked_jxa(
            am._SCRIPT_SAVE_ATTACHMENT,
            {"message_id": "103", "filename": "invoice.pdf", "dest_path": "/tmp/invoice.pdf", "account": "iCloud", "mailbox": "INBOX"},
        )
        self.assertTrue(env_save["ok"])
        self.assertEqual(env_save["data"]["status"], "saved")
        self.assertEqual(env_save["data"]["saved_path"], "/tmp/invoice.pdf")
        self.assertEqual(
            env_save["__meta"]["savedAttachments"],
            [{"name": "invoice.pdf", "dest": "/tmp/invoice.pdf"}],
        )

        env_draft = self._run_mocked_jxa(
            am._SCRIPT_CREATE_DRAFT,
            {
                "to": [{"address": "bob@corp.cn", "name": "Bob"}],
                "cc": [{"address": "carol@corp.cn"}],
                "bcc": [],
                "subject": "Re: Q4 报销单",
                "body": "收到，谢谢！",
                "sender": "alice@icloud.com",
                "visible": True,
            },
        )
        self.assertTrue(env_draft["ok"])
        self.assertEqual(env_draft["data"]["status"], "draft_created")
        self.assertFalse(env_draft["data"]["sent"])
        self.assertEqual(env_draft["data"]["draft_id"], 888)
        self.assertFalse(env_draft["__meta"]["sendCalled"])
        self.assertEqual(env_draft["__meta"]["draftCount"], 1)

    def test_jxa_localized_1743_error_number_detected(self) -> None:
        env = self._run_mocked_jxa(
            am._SCRIPT_STATUS,
            {},
            extra_setup="__state.permissionDenied = true;",
        )
        self.assertFalse(env["ok"])
        self.assertEqual(env["error_type"], "permission_denied")
        self.assertEqual(env["error_code"], -1743)


if __name__ == "__main__":
    unittest.main()
