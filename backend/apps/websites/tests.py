from django.urls import reverse

from apps.accounts.models import Membership, Organization, User
from apps.accounts.tests import PASSWORD, BaseAPITestCase, auth, register
from apps.knowledge.models import KnowledgeBase

from .models import Website

VALID = {
    "name": "Main Site",
    "url": "https://abc.com",
    "company_name": "ABC Ltd",
    "industry": "Retail",
    "business_hours": {"Mon": "09:00-17:00", "sun": "closed"},
    "faqs": [{"question": "Do you ship?", "answer": "Yes, worldwide."}],
    "products_services": ["Consulting", {"name": "Support plan", "price": "$49"}],
    "social_links": {"Facebook": "https://facebook.com/abc"},
    "allowed_domains": ["https://www.abc.com/page", "shop.abc.com", "ABC.com"],
    "timezone": "Asia/Karachi",
}


class WebsiteTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.a = register(self.client, "a@a.com", "Alpha").data
        self.b = register(self.client, "b@b.com", "Beta").data
        self.client.credentials()
        auth(self.client, self.a["tokens"])

    def create(self, **over):
        return self.client.post(reverse("website-list"), {**VALID, **over}, format="json")

    def test_create_normalizes_data_and_makes_knowledge_base(self):
        r = self.create()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["business_hours"], {"mon": "09:00-17:00", "sun": "closed"})
        self.assertEqual(r.data["products_services"][0], {"name": "Consulting"})
        self.assertEqual(r.data["social_links"], {"facebook": "https://facebook.com/abc"})
        self.assertEqual(r.data["allowed_domains"], ["www.abc.com", "shop.abc.com", "abc.com"])
        site = Website.objects.get(id=r.data["id"])
        self.assertEqual(site.organization.name, "Alpha")
        self.assertEqual(KnowledgeBase.objects.filter(website=site, organization=site.organization).count(), 1)
        self.assertEqual(r.data["knowledge_bases_count"], 1)

    def test_client_cannot_choose_organization(self):
        org_b = self.b["organizations"][0]["organization"]["id"]
        r = self.create(organization=org_b)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Website.objects.get(id=r.data["id"]).organization.name, "Alpha")

    def test_validation_errors(self):
        cases = {
            "url": "not a url",
            "business_hours": {"mon": "9-5"},
            "faqs": [{"question": "", "answer": "x"}],
            "social_links": {"x": "javascript:alert(1)"},
            "allowed_domains": ["bad domain!"],
            "timezone": "Mars/Base",
        }
        for field, bad in cases.items():
            r = self.create(**{field: bad})
            self.assertEqual(r.status_code, 400, field)
            self.assertIn(field, r.data, field)
        self.assertEqual(self.create(business_hours={"mon": "17:00-09:00"}).status_code, 400)

    def test_duplicate_url_blocked_per_organization_only(self):
        self.assertEqual(self.create().status_code, 201)
        self.assertEqual(self.create(url="HTTPS://ABC.COM").status_code, 400)
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.create().status_code, 201)  # another tenant may add the same site

    def test_list_search_filter(self):
        self.create()
        self.create(name="Shop", url="https://shop.com", industry="Fashion", company_name="Shop Inc")
        url = reverse("website-list")
        self.assertEqual(self.client.get(url).data["count"], 2)
        self.assertEqual(self.client.get(url, {"search": "shop"}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"industry": "retail"}).data["count"], 1)

    def test_update(self):
        wid = self.create().data["id"]
        r = self.client.patch(reverse("website-detail", args=[wid]), {"description": "New"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["description"], "New")
        # editing a site without changing its URL must not trip the duplicate check
        r = self.client.put(reverse("website-detail", args=[wid]), {**VALID, "name": "Renamed"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def test_cross_tenant_isolation(self):
        wid = self.create().data["id"]
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(reverse("website-list")).data["count"], 0)
        detail = reverse("website-detail", args=[wid])
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.patch(detail, {"name": "x"}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(detail).status_code, 404)
        self.assertTrue(Website.objects.filter(id=wid).exists())
        # even naming org A in the header gives no access
        org_a = self.a["organizations"][0]["organization"]["id"]
        auth(self.client, self.b["tokens"], org=org_a)
        self.assertEqual(self.client.get(reverse("website-list")).status_code, 403)

    def test_roles(self):
        wid = self.create().data["id"]
        org = Organization.objects.get(name="Alpha")
        for email, role in (("viewer@a.com", "viewer"), ("member@a.com", "member")):
            Membership.objects.create(user=User.objects.create_user(email, PASSWORD), organization=org, role=role)

        def login(email):
            return self.client.post(reverse("login"), {"email": email, "password": PASSWORD}, format="json").data["tokens"]

        auth(self.client, login("viewer@a.com"))
        self.assertEqual(self.client.get(reverse("website-list")).status_code, 200)
        self.assertEqual(self.create(url="https://v.com").status_code, 403)

        auth(self.client, login("member@a.com"))
        self.assertEqual(self.create(url="https://m.com").status_code, 201)
        self.assertEqual(self.client.delete(reverse("website-detail", args=[wid])).status_code, 403)

        auth(self.client, self.a["tokens"])  # owner
        self.assertEqual(self.client.delete(reverse("website-detail", args=[wid])).status_code, 204)

    def test_requires_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("website-list")).status_code, 401)
