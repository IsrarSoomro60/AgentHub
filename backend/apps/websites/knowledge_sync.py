"""
Keeps a website's knowledge in step with the website itself ("Add website -> knowledge is created automatically").

Each website owns one knowledge base with two managed sources:
  * a crawl of the website URL, and
  * a "business profile" text built from the details the user typed in (contact, hours, products, FAQs ...).
"""
from apps.knowledge.models import KnowledgeBase, KnowledgeSource
from apps.knowledge.tasks import enqueue_indexing

DAY_NAMES = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
DAY_ORDER = list(DAY_NAMES)


def build_profile_text(website) -> str:
    lines = [f"Business profile for {website.company_name or website.name}"]

    def add(label, value):
        if value:
            lines.append(f"{label}: {value}")

    add("Website", website.url)
    add("Industry", website.industry)
    add("About", website.description)
    add("Email", website.contact_email)
    add("Phone", website.contact_phone)
    add("Address", website.address)
    if website.business_hours:
        hours = "; ".join(
            f"{DAY_NAMES[d]} {website.business_hours[d]}" for d in DAY_ORDER if d in website.business_hours
        )
        add(f"Business hours ({website.timezone})", hours)
    if website.social_links:
        add("Social media", ", ".join(f"{k}: {v}" for k, v in website.social_links.items()))
    if website.products_services:
        lines.append("Products and services:")
        for item in website.products_services:
            extra = " - ".join(x for x in (item.get("description"), item.get("price")) if x)
            lines.append(f"- {item['name']}" + (f": {extra}" if extra else ""))
    if website.faqs:
        lines.append("Frequently asked questions:")
        for faq in website.faqs:
            lines.append(f"Question: {faq['question']}\nAnswer: {faq['answer']}")
    return "\n".join(lines)


def ensure_website_knowledge(website) -> KnowledgeBase:
    """Create or refresh the managed knowledge for a website; only changed sources are re-indexed."""
    kb = website.knowledge_bases.order_by("created_at").first()
    if kb is None:
        kb = KnowledgeBase.objects.create(
            organization=website.organization, website=website, name=f"{website.name} Knowledge Base"
        )
    managed = KnowledgeSource.objects.filter(knowledge_base=kb)

    crawl = managed.filter(options__auto_crawl=True).first()
    if crawl is None:
        crawl = KnowledgeSource.objects.create(
            organization=website.organization,
            knowledge_base=kb,
            source_type=KnowledgeSource.SourceType.WEBSITE_CRAWL,
            title=f"Website: {website.url}"[:255],
            url=website.url,
            options={"auto_crawl": True, "max_pages": 20, "max_depth": 2},
        )
        enqueue_indexing(crawl)
    elif crawl.url != website.url:
        crawl.url, crawl.title = website.url, f"Website: {website.url}"[:255]
        crawl.save(update_fields=["url", "title", "updated_at"])
        enqueue_indexing(crawl)

    text = build_profile_text(website)
    profile = managed.filter(options__auto_profile=True).first()
    if profile is None:
        profile = KnowledgeSource.objects.create(
            organization=website.organization,
            knowledge_base=kb,
            source_type=KnowledgeSource.SourceType.TEXT,
            title="Business profile",
            text_content=text,
            options={"auto_profile": True},
        )
        enqueue_indexing(profile)
    elif profile.text_content != text:
        profile.text_content = text
        profile.save(update_fields=["text_content", "updated_at"])
        enqueue_indexing(profile)
    return kb
