# License: MIT. See LICENSE
from unittest.mock import Mock, patch
from unittest import TestCase

import frappe
from frappe.website.doctype.blog_post.blog_post import get_blog_list


class TestBlogPagination(TestCase):
	def test_pagination_uses_only_integers(self):
		with patch.object(frappe, "db", Mock()) as db:
			with patch.object(frappe.local, "form_dict", frappe._dict(), create=True):
				db.sql.return_value = []
				for limit, start, expected in (
					("25", "10", "limit 10, 25"),
					("invalid", "unexpected", "limit 0, 0"),
				):
					get_blog_list("Blog Post", limit_start=start, limit_page_length=limit)
					self.assertTrue(db.sql.call_args[0][0].strip().endswith(expected))
