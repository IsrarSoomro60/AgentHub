import {
  AlignLeft,
  ArrowLeft,
  BookOpen,
  FileText,
  Globe,
  HelpCircle,
  Package,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  type LucideIcon,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { KnowledgeBase, KnowledgeSource, Paged, SearchHit, SourceStatus, SourceType } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmDialog, Modal } from "../components/Modal";
import { FaqEditor } from "../components/editors";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Field,
  PageHeader,
  Pagination,
  ProgressBar,
  Select,
  Skeleton,
  SkeletonTable,
  TD,
  TH,
  TR,
  TBody,
  THead,
  Table,
  Textarea,
  Tooltip,
} from "../components/ui";
import { when } from "../lib/format";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";

export const SOURCE_LABELS: Record<SourceType, string> = {
  website_crawl: "Crawl a website",
  url: "One web page",
  pdf: "PDF file",
  document: "Text file (.txt, .md)",
  text: "Typed text",
  faq: "Questions and answers",
  product: "Products or services",
};

const SOURCE_ICON: Record<SourceType, LucideIcon> = {
  website_crawl: Globe,
  url: Globe,
  pdf: FileText,
  document: FileText,
  text: AlignLeft,
  faq: HelpCircle,
  product: Package,
};

const QUICK_ADD_CARDS: { type: SourceType; title: string; icon: LucideIcon; description: string }[] = [
  { type: "url", title: "Website URL", icon: Globe, description: "Read a public web page or crawl a site" },
  { type: "pdf", title: "Upload PDF", icon: FileText, description: "Guides, manuals, and policy PDFs" },
  { type: "text", title: "Add text", icon: AlignLeft, description: "Paste notes, scripts, or policies" },
  { type: "faq", title: "FAQs", icon: HelpCircle, description: "Question and answer pairs" },
];

const STATUS: Record<SourceStatus, { tone: "green" | "amber" | "red" | "blue"; label: string }> = {
  indexed: { tone: "green", label: "Ready" },
  pending: { tone: "blue", label: "Waiting" },
  processing: { tone: "amber", label: "Indexing" },
  failed: { tone: "red", label: "Failed" },
};

export const isBusy = (s: { status: SourceStatus }) => s.status === "pending" || s.status === "processing";

interface Item {
  name: string;
  description: string;
  price: string;
}

function AddSource({
  baseId,
  initialType = "text",
  onClose,
  onAdded,
}: {
  baseId: string;
  initialType?: SourceType;
  onClose: () => void;
  onAdded: () => void;
}) {
  const [type, setType] = useState<SourceType>(initialType);
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [maxPages, setMaxPages] = useState("20");
  const [maxDepth, setMaxDepth] = useState("2");
  const [file, setFile] = useState<File | null>(null);
  const [faqs, setFaqs] = useState([{ question: "", answer: "" }]);
  const [items, setItems] = useState<Item[]>([{ name: "", description: "", price: "" }]);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const fields = error instanceof ApiError ? error.fields : {};
  const fe = (k: string) => fields[k]?.[0];
  const needsFile = type === "pdf" || type === "document";
  const needsUrl = type === "website_crawl" || type === "url";

  const ready =
    (needsFile && !!file) ||
    (needsUrl && !!url.trim()) ||
    (type === "text" && !!text.trim()) ||
    (type === "faq" && faqs.some((f) => f.question.trim() && f.answer.trim())) ||
    (type === "product" && items.some((i) => i.name.trim()));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (needsFile && file) {
        const form = new FormData();
        form.set("knowledge_base", baseId);
        form.set("source_type", type);
        form.set("title", title || file.name);
        form.set("file", file);
        await api("knowledge-sources/", { method: "POST", form });
      } else {
        const body: Record<string, unknown> = { knowledge_base: baseId, source_type: type, title };
        if (needsUrl) body.url = url.trim();
        if (type === "website_crawl") {
          body.max_pages = Number(maxPages);
          body.max_depth = Number(maxDepth);
        }
        if (type === "text") body.text_content = text;
        if (type === "faq") body.faqs = faqs.filter((f) => f.question.trim() || f.answer.trim());
        if (type === "product") {
          body.items = items
            .filter((i) => i.name.trim())
            .map((i) => Object.fromEntries(Object.entries(i).filter(([, v]) => v.trim())));
        }
        await api("knowledge-sources/", { method: "POST", body });
      }
      onAdded();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  const shown = ["non_field_errors", "detail", ...Object.keys(fields)].filter(
    (k) => !["file", "url", "title", "text_content", "faqs", "items", "max_pages", "max_depth", "source_type"].includes(k),
  );

  return (
    <Modal title="Add knowledge" description="Add content so your AI agents can answer questions accurately." onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        {error != null && !(error instanceof ApiError && Object.keys(fields).length && shown.length === 0) && (
          <ErrorNote error={error} />
        )}
        <Select
          label="What are you adding?"
          value={type}
          onChange={(e) => {
            setType(e.target.value as SourceType);
            setError(null);
          }}
          error={fe("source_type")}
        >
          {(["text", "url", "website_crawl", "pdf", "document", "faq", "product"] as SourceType[]).map((t) => (
            <option key={t} value={t}>
              {SOURCE_LABELS[t]}
            </option>
          ))}
        </Select>
        <Field label="Title" optional value={title} onChange={(e) => setTitle(e.target.value)} error={fe("title")} />
        {needsUrl && (
          <Field
            label="Address"
            type="url"
            placeholder="https://www.example.com/pricing"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            error={fe("url")}
            hint="Only public websites can be read."
          />
        )}
        {type === "website_crawl" && (
          <div className="grid grid-cols-2 gap-4">
            <Field label="Most pages" type="number" min={1} max={100} value={maxPages} onChange={(e) => setMaxPages(e.target.value)} error={fe("max_pages")} />
            <Field
              label="How deep"
              type="number"
              min={0}
              max={3}
              value={maxDepth}
              onChange={(e) => setMaxDepth(e.target.value)}
              error={fe("max_depth")}
              hint="Links followed from the first page."
            />
          </div>
        )}
        {needsFile && (
          <div className="space-y-1.5">
            <label htmlFor="src-file" className="block text-sm font-medium text-ink">
              {type === "pdf" ? "PDF file" : "Text file"}
            </label>
            <input
              id="src-file"
              type="file"
              accept={type === "pdf" ? ".pdf,application/pdf" : ".txt,.md,text/plain,text/markdown"}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="block w-full rounded-control border border-dashed border-border-strong bg-background/60 p-3 text-sm text-ink file:mr-3 file:rounded-control file:border-0 file:bg-primary-soft file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-primary-text hover:file:bg-primary-muted"
            />
            <p className="text-xs text-ink-secondary">Up to 10 MB.</p>
            {fe("file") && <p className="text-xs font-medium text-danger-text">{fe("file")}</p>}
          </div>
        )}
        {type === "text" && <Textarea label="Text" rows={8} value={text} onChange={(e) => setText(e.target.value)} error={fe("text_content")} />}
        {type === "faq" && (
          <>
            <FaqEditor value={faqs} onChange={setFaqs} />
            {fe("faqs") && <p className="text-xs font-medium text-danger-text">{fe("faqs")}</p>}
          </>
        )}
        {type === "product" && (
          <div className="space-y-3">
            {items.map((it, i) => (
              <div key={i} className="grid gap-2 rounded-control border border-border bg-background/50 p-3 sm:grid-cols-2">
                <Field
                  label={`Name ${i + 1}`}
                  value={it.name}
                  onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))}
                />
                <Field
                  label={`Price ${i + 1}`}
                  value={it.price}
                  onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, price: e.target.value } : x)))}
                />
                <div className="sm:col-span-2">
                  <Field
                    label={`Description ${i + 1}`}
                    value={it.description}
                    onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)))}
                  />
                </div>
              </div>
            ))}
            <Button type="button" variant="secondary" size="sm" onClick={() => setItems([...items, { name: "", description: "", price: "" }])}>
              <Plus aria-hidden />
              Add another item
            </Button>
            {fe("items") && <p className="text-xs font-medium text-danger-text">{fe("items")}</p>}
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={busy} disabled={!ready}>
            Add
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function SearchTest({ baseId }: { baseId: string }) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function run(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ results: SearchHit[] }>(`knowledge-bases/${baseId}/search/`, { method: "POST", body: { query, top_k: 5 } });
      setHits(r.results);
    } catch (err) {
      setError(err);
      setHits(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Test knowledge search" description="Try a question to see which passages your agent will retrieve.">
      <form onSubmit={run} className="flex gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-muted" aria-hidden />
          <input
            aria-label="Question"
            className="input pl-9"
            placeholder="What are your opening hours?"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <Button type="submit" loading={busy} disabled={!query.trim()}>
          Search
        </Button>
      </form>
      <ErrorNote error={error} />
      {hits && hits.length === 0 && (
        <p className="text-sm text-ink-secondary">Nothing found. Add more knowledge or wait until sources finish indexing.</p>
      )}
      {hits && hits.length > 0 && (
        <ol className="space-y-3">
          {hits.map((h) => (
            <li key={h.chunk_id} className="rounded-control border border-border bg-background/60 p-3.5 text-sm">
              <div className="mb-1.5 flex items-center justify-between gap-2 text-xs text-ink-secondary">
                <span className="truncate font-medium text-ink">{h.source_title || h.source_url || "Source"}</span>
                <Badge tone="indigo">{(h.score * 100).toFixed(0)}% match</Badge>
              </div>
              <p className="whitespace-pre-line leading-relaxed text-ink-secondary">
                {h.content.length > 400 ? `${h.content.slice(0, 400)}…` : h.content}
              </p>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

export default function KnowledgeDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { active } = useAuth();
  const toast = useToast();
  const base = useResource<KnowledgeBase>(`knowledge-bases/${id}/`);
  const [page, setPage] = useState(1);
  const sources = useResource<Paged<KnowledgeSource>>(
    "knowledge-sources/",
    { knowledge_base: id, page },
    { pollMs: 3000, poll: (d) => d.results.some(isBusy) },
  );
  const [addModalType, setAddModalType] = useState<SourceType | null>(null);
  const [removing, setRemoving] = useState<KnowledgeSource | null>(null);
  const [deletingBase, setDeletingBase] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const role = active?.role;
  const writable = can(role, "member");

  async function resyncAll() {
    setBusy(true);
    try {
      const r = await api<{ queued: number }>(`knowledge-bases/${id}/resync/`, { method: "POST" });
      toast("success", r.queued ? `Re-reading ${r.queued} source${r.queued === 1 ? "" : "s"}.` : "Nothing to re-read right now.");
      await sources.reload();
    } catch (e) {
      toast("error", e instanceof ApiError ? e.message : "Could not start.");
    } finally {
      setBusy(false);
    }
  }

  async function resyncOne(s: KnowledgeSource) {
    try {
      await api(`knowledge-sources/${s.id}/resync/`, { method: "POST" });
      toast("success", `Re-syncing "${s.title || s.url || "source"}".`);
      await sources.reload();
    } catch (e) {
      toast("error", e instanceof ApiError ? e.message : "Could not start.");
    }
  }

  async function removeSource() {
    if (!removing) return;
    setBusy(true);
    setActionError(null);
    try {
      await api(`knowledge-sources/${removing.id}/`, { method: "DELETE" });
      setRemoving(null);
      toast("success", "Source deleted.");
      await Promise.all([sources.reload(), base.reload()]);
    } catch (e) {
      setActionError(e);
    } finally {
      setBusy(false);
    }
  }

  async function removeBase() {
    setBusy(true);
    setActionError(null);
    try {
      await api(`knowledge-bases/${id}/`, { method: "DELETE" });
      toast("success", "Knowledge base deleted.");
      navigate("/knowledge", { replace: true });
    } catch (e) {
      setActionError(e);
      setBusy(false);
    }
  }

  if (base.loading && !base.data) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-64" />
        <SkeletonTable rows={4} columns={5} />
      </div>
    );
  }

  if (base.error != null) {
    return (
      <div className="space-y-4">
        <Link to="/knowledge" className="inline-flex items-center gap-1.5 text-sm font-medium text-primary-text hover:underline">
          <ArrowLeft className="size-4" aria-hidden />
          Back to knowledge
        </Link>
        <ErrorNote error={base.error} />
      </div>
    );
  }

  const list = sources.data?.results ?? [];

  return (
    <div className="space-y-6">
      <Link to="/knowledge" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to knowledge
      </Link>

      <PageHeader
        title={base.data?.name || "Knowledge Base"}
        subtitle={base.data?.description || `${base.data?.chunks_count ?? 0} passages indexed from ${base.data?.sources_count ?? 0} sources`}
        actions={
          writable && (
            <>
              <Button variant="secondary" onClick={resyncAll} loading={busy}>
                <RefreshCw aria-hidden />
                Re-sync all
              </Button>
              <Button onClick={() => setAddModalType("text")}>
                <Plus aria-hidden />
                Add knowledge
              </Button>
            </>
          )
        }
      />

      {/* 4 Add-Source Cards matching the Knowledge Base design */}
      {writable && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {QUICK_ADD_CARDS.map((card) => {
            const Icon = card.icon;
            return (
              <button
                key={card.type}
                type="button"
                onClick={() => setAddModalType(card.type)}
                className="group flex flex-col justify-between rounded-card border border-border bg-surface p-4 text-left shadow-card transition-all hover:border-primary/50 hover:shadow-popover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                <div>
                  <span className="text-xs font-medium text-ink-secondary">Add source</span>
                  <div className="mt-1.5 flex items-center gap-2">
                    <Icon className="size-4 shrink-0 text-ink" aria-hidden />
                    <span className="text-sm font-semibold text-ink">{card.title}</span>
                  </div>
                </div>
                <div className="mt-4 flex items-center justify-between">
                  <span className="inline-flex size-8 items-center justify-center rounded-control bg-surface-muted text-ink-secondary group-hover:bg-primary-soft group-hover:text-primary-text">
                    <Icon className="size-4" aria-hidden />
                  </span>
                  <span className="inline-flex size-7 items-center justify-center rounded-control border border-border text-ink-secondary transition-colors group-hover:border-primary group-hover:bg-primary group-hover:text-primary-foreground">
                    <Plus className="size-4" aria-hidden />
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {sources.error != null && <ErrorNote error={sources.error} />}

      {/* Sources Section */}
      <div className="space-y-3">
        <h2 className="text-base font-semibold text-ink">Sources</h2>

        {sources.loading && !sources.data && <SkeletonTable rows={4} columns={5} />}

        {list.length === 0 && !sources.loading && (
          <EmptyState
            icon={BookOpen}
            title="Add your first knowledge source"
            text="Connect websites, upload documents, or add text to train your AI agents."
            action={
              writable && (
                <Button onClick={() => setAddModalType("url")}>
                  <Plus aria-hidden />
                  Add Knowledge Source
                </Button>
              )
            }
          />
        )}

        {list.length > 0 && (
          <Table label="Knowledge sources">
            <THead>
              <TR className="hover:bg-transparent">
                <TH>Source Name</TH>
                <TH>Type</TH>
                <TH>Status</TH>
                <TH>Last Synced</TH>
                <TH className="text-right">Actions</TH>
              </TR>
            </THead>
            <TBody>
              {list.map((s) => {
                const TypeIcon = SOURCE_ICON[s.source_type];
                const canResync =
                  writable && s.source_type !== "text" && s.source_type !== "faq" && s.source_type !== "product" && !isBusy(s);
                return (
                  <TR key={s.id}>
                    <TD className="max-w-xs">
                      <div className="truncate font-medium text-ink">{s.title || s.file_name || s.url || "Untitled"}</div>
                      <div className="text-xs text-ink-muted">
                        {s.chunk_count} passage{s.chunk_count === 1 ? "" : "s"}
                        {s.managed && " · Synced from website settings"}
                      </div>
                      {s.status === "failed" && s.error && (
                        <div className="mt-1 text-xs font-medium text-danger-text">{s.error}</div>
                      )}
                    </TD>
                    <TD>
                      <span className="inline-flex items-center gap-2 text-ink-secondary">
                        <TypeIcon className="size-4 shrink-0 text-ink-muted" aria-hidden />
                        <span>{SOURCE_LABELS[s.source_type]}</span>
                      </span>
                    </TD>
                    <TD>
                      <div className="flex flex-col gap-1.5">
                        <Badge tone={STATUS[s.status].tone} dot>
                          {STATUS[s.status].label}
                        </Badge>
                        {s.status === "processing" && (
                          <ProgressBar value={65} max={100} tone="warning" label="Indexing progress" className="h-1.5 w-28" />
                        )}
                      </div>
                    </TD>
                    <TD className="whitespace-nowrap text-ink-secondary">
                      {s.last_synced_at ? when(s.last_synced_at) : when(s.created_at)}
                    </TD>
                    <TD className="whitespace-nowrap text-right">
                      <div className="inline-flex items-center justify-end gap-1">
                        {canResync && (
                          <Tooltip content="Re-sync source">
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              onClick={() => void resyncOne(s)}
                              aria-label={`Read ${s.title || s.url || "source"} again`}
                            >
                              <RefreshCw />
                            </Button>
                          </Tooltip>
                        )}
                        {writable && !s.managed && (
                          <Tooltip content="Delete source">
                            <Button
                              variant="danger-ghost"
                              size="icon-sm"
                              onClick={() => {
                                setActionError(null);
                                setRemoving(s);
                              }}
                              aria-label={`Delete ${s.title || s.url || "source"}`}
                            >
                              <Trash2 />
                            </Button>
                          </Tooltip>
                        )}
                      </div>
                    </TD>
                  </TR>
                );
              })}
            </TBody>
          </Table>
        )}

        {sources.data && <Pagination page={page} count={sources.data.count} onPage={setPage} />}
      </div>

      {id && <SearchTest baseId={id} />}

      {can(role, "admin") && (
        <div className="flex justify-end pt-2">
          <Button
            variant="danger-ghost"
            onClick={() => {
              setActionError(null);
              setDeletingBase(true);
            }}
          >
            <Trash2 aria-hidden />
            Delete this knowledge base
          </Button>
        </div>
      )}

      {addModalType && id && (
        <AddSource
          baseId={id}
          initialType={addModalType}
          onClose={() => setAddModalType(null)}
          onAdded={() => {
            setAddModalType(null);
            toast("success", "Added. Reading it now.");
            void Promise.all([sources.reload(), base.reload()]);
          }}
        />
      )}

      {removing && (
        <ConfirmDialog
          title="Delete this source?"
          confirmLabel="Delete source"
          busy={busy}
          error={actionError != null ? <ErrorNote error={actionError} /> : null}
          onConfirm={removeSource}
          onClose={() => setRemoving(null)}
          message={<p>Remove &ldquo;{removing.title || removing.url || "this source"}&rdquo; and all of its indexed passages? This cannot be undone.</p>}
        />
      )}

      {deletingBase && (
        <ConfirmDialog
          title="Delete this knowledge base?"
          confirmLabel="Delete knowledge base"
          busy={busy}
          error={actionError != null ? <ErrorNote error={actionError} /> : null}
          onConfirm={removeBase}
          onClose={() => setDeletingBase(false)}
          message={<p>This removes the knowledge base and all of its sources. Agents linked to it will no longer use it. This cannot be undone.</p>}
        />
      )}
    </div>
  );
}
