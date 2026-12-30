# License: MIT. See LICENSE
from unittest.mock import Mock, patch
from tempfile import mkdtemp
from unittest import TestCase
import shutil

import frappe
from frappe.core.doctype.file import file
from frappe.utils import file_manager


class TestFileURLPermissions(TestCase):
	def setUp(self):
		self.root = mkdtemp()
		self.addCleanup(shutil.rmtree, self.root, True)
		# frappe.init is not run in these unit tests; before_insert expects the
		# observer list that frappe.init normally creates on frappe.local.
		frappe.local.rollback_observers = []
		for folder in ("public", "private"):
			os_mkdir = "{0}/{1}/files".format(self.root, folder)
			import os
			os.makedirs(os_mkdir)

		for target, key, value in (
			(frappe.local, "site_path", self.root),
			(frappe, "request", None),
			(frappe, "db", Mock()),
			(file, "get_url", lambda: "https://example.test"),
			(file, "_", str),
			(frappe, "throw", self.raise_error),
		):
			context = patch.object(target, key, value, create=True)
			context.start()
			self.addCleanup(context.stop)

	@staticmethod
	def raise_error(message, exc=frappe.ValidationError, **kwargs):
		raise exc(message)

	def make_file(self, url):
		# Exercise before_insert without loading DocType metadata or touching a database.
		doc = object.__new__(file.File)
		doc.__dict__.update(
			file_url=url,
			file_name=None,
			flags=frappe._dict(),
			is_folder=0,
			is_home_folder=0,
			file_size=None,
			folder="Home",
			attached_to_doctype=None,
			# keep keys the ported before_insert reads via .get() in __dict__:
			# get() would otherwise consult DocType meta, which these unit
			# tests deliberately avoid.
			content=b"",
			decode=False,
		)
		doc.get_content = Mock(return_value=b"example")
		doc.save_file = Mock()
		doc.validate_duplicate_entry = Mock()
		return doc

	def test_invalid_paths_rejected_before_read(self):
		import os
		os.symlink(self.root + "/public/files-other", self.root + "/public/files/link")
		for url in ("/files/../sample.txt", "/files/%2e%2e/sample.txt", "/files/link/sample.txt"):
			with self.subTest(url=url):
				doc = self.make_file(url)
				with self.assertRaises(frappe.ValidationError):
					doc.before_insert()
				doc.get_content.assert_not_called()
				doc.save_file.assert_not_called()

	def test_private_reference_requires_download_permission(self):
		for source in (None, frappe._dict(file_url="/private/files/Sample.txt")):
			with patch.object(file, "find_file_by_url", return_value=source):
				doc = self.make_file("https://example.test/private/files/sample.txt")
				doc.flags.ignore_permissions = True
				with self.assertRaises(frappe.PermissionError):
					doc.before_insert()
				doc.get_content.assert_not_called()

	def test_authorized_private_reference(self):
		doc = self.make_file("/private/files/my%20sample.txt")
		source = frappe._dict(file_url="/private/files/my sample.txt")
		with patch.object(file, "find_file_by_url", return_value=source) as lookup:
			doc.before_insert()
			lookup.assert_called_once_with(source.file_url)
		self.assertEqual(doc.is_private, 1)

	def test_uploads_without_private_reference(self):
		for url in (None, "/files/sample.txt", "https://other.test/files/sample.txt"):
			doc = self.make_file(url)
			doc.file_name = "sample.txt"
			doc.content = b"example"
			doc.is_private = 1
			with patch.object(file, "find_file_by_url") as lookup:
				doc.before_insert()
				lookup.assert_not_called()
			self.assertEqual(doc.save_file.call_count, 0 if doc.is_remote_file else 1)

	def test_private_upload_with_content_generates_its_own_url(self):
		doc = self.make_file("/private/files/sample.txt")
		doc.file_name = "sample.txt"
		doc.content = b"example"
		with patch.object(file, "find_file_by_url") as lookup:
			doc.before_insert()
			lookup.assert_not_called()
		self.assertIsNone(doc.file_url)
		self.assertEqual(doc.file_name, "sample.txt")
		self.assertEqual(doc.is_private, 1)
		doc.save_file.assert_called_once_with(content=b"example", decode=False)

	def test_server_generated_file(self):
		name = "email_50%20Rabatt.pdf"
		content = b"PDF sample"
		doc = self.make_file("/private/files/" + name)
		doc.file_name = name
		doc.decode = False
		doc.__dict__["__islocal"] = True
		doc.name = None
		del doc.get_content, doc.save_file

		def insert():
			doc.before_insert()
			doc.validate()

		doc.insert = insert
		frappe.db.sql.return_value = []
		frappe.db.sql_list.return_value = []
		frappe.db.exists.return_value = False
		with patch.object(file_manager, "get_max_file_size", return_value=1024):
			with patch.object(file_manager, "call_hook_method"):
				with patch.object(file_manager, "get_hook_method", return_value=file_manager.save_file_on_filesystem):
					with patch.object(file, "call_hook_method"):
						with patch.object(file, "get_hook_method", return_value=None):
							with patch.object(frappe, "form_dict", frappe._dict()):
								with patch.object(frappe, "get_all", return_value=[]):
									with patch.object(frappe, "get_value", return_value=None):
										with patch.object(frappe, "get_doc", return_value=doc):
											with patch.object(file, "find_file_by_url") as lookup:
												file_manager.save_file(name, content, None, None, is_private=1)
												lookup.assert_not_called()

		self.assertTrue(doc.file_url.startswith("/private/files/"))
		with open(self.root + doc.file_url, "rb") as f:
			self.assertEqual(f.read(), content)

	def test_changing_existing_reference_requires_permission(self):
		import os
		doc = self.make_file("/private/files/sample.txt")
		doc.is_private = 1
		doc.file_name = "original.txt"
		doc.__dict__["__islocal"] = False
		doc._doc_before_save = frappe._dict(file_url="/private/files/original.txt", is_private=1)
		with open(self.root + "/private/files/sample.txt", "wb"):
			pass
		with patch.object(file, "find_file_by_url", return_value=None):
			with self.assertRaises(frappe.PermissionError):
				doc.validate()
