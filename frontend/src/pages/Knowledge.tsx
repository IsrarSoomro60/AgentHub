import { BookOpen, ChevronRight, FileText, Globe, Layers, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { KnowledgeBase, Paged, Website } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Modal } from "../components/Modal";
import {
  Button,
  EmptyState,
  ErrorNote,
  Field,
  IconTile,
  PageHeader,
  Pagination,
  Select,
  SkeletonCards,
  Textarea,
} from "../components/ui";
import { can } from "../lib/roles";
import { useResource } from "../lib/useResource";

function NewBase({ websites, onClose }: { websites: Website[]; onClose: () => void }) {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [website, setWebsite] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const fields = error instanceof ApiError ? error.fields : {};

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const kb = await api<KnowledgeBase>("knowledge-bases/", {
        method: "POST",
        body: { name, description, website: website || null },
      });
      navigate(`/knowledge/${kb.id}`);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <Modal title="New knowledge base" description="Group related web pages, documents, and FAQs for your agents." onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        {!Object.keys(fields).length && <ErrorNote error={error} />}
        <Field label="Name" required placeholder="e.g., Help Center Docs" value={name} onChange={(e) => setName(e.target.value)} error={fields.name?.[0]} />
        <Textarea label="Description" optional rows={2} placeholder="What topics does this knowledge base cover?" value={description} onChange={(e) => setDescription(e.target.value)} />
        <Select label="Website" optional value={website} onChange={(e) => setWebsite(e.target.value)} error={fields.website?.[0]}>
          <option value="">Not linked to a website</option>
          {websites.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </Select>
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={busy} disabled={!name.trim()}>
            Create
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function Knowledge() {
  const { active } = useAuth();
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(false);
  const list = useResource<Paged<KnowledgeBase>>("knowledge-bases/", { page });
  const websites = useResource<Paged<Website>>("websites/");
  const names = new Map((websites.data?.results ?? []).map((w) => [w.id, w.name]));
  const canAdd = can(active?.role, "member");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Knowledge Base"
        subtitle="Connect websites, upload documents, or add FAQs to train your AI agents."
        actions={
          canAdd && (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden />
              New knowledge base
            </Button>
          )
        }
      />

      {list.loading && !list.data && <SkeletonCards count={4} />}
      {list.error != null && <ErrorNote error={list.error} />}

      {list.data && list.data.results.length === 0 && (
        <EmptyState
          icon={BookOpen}
          title="No knowledge bases yet"
          text="A knowledge base is created automatically when you add a website, or you can create one manually to upload PDFs, FAQs, and text."
          action={
            canAdd && (
              <Button onClick={() => setCreating(true)}>
                <Plus aria-hidden />
                New knowledge base
              </Button>
            )
          }
        />
      )}

      {list.data && list.data.results.length > 0 && (
        <>
          <ul className="grid gap-4 md:grid-cols-2">
            {list.data.results.map((kb) => (
              <li key={kb.id}>
                <Link
                  to={`/knowledge/${kb.id}`}
                  className="group flex flex-col justify-between rounded-card border border-border bg-surface p-5 shadow-card transition-all hover:border-primary/50 hover:shadow-popover"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-3">
                      <IconTile icon={BookOpen} tone="primary" />
                      <div className="min-w-0">
                        <h2 className="truncate text-base font-semibold text-ink group-hover:text-primary-text">
                          {kb.name}
                        </h2>
                        <p className="mt-0.5 flex items-center gap-1.5 truncate text-sm text-ink-secondary">
                          <Globe className="size-3.5 shrink-0 text-ink-muted" aria-hidden />
                          <span>{kb.website ? names.get(kb.website) ?? "Website" : "Not linked to a website"}</span>
                        </p>
                      </div>
                    </div>
                    <ChevronRight className="mt-1 size-4 shrink-0 text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-primary-text" aria-hidden />
                  </div>

                  <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border/70 pt-3 text-xs text-ink-secondary">
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-surface-muted px-2.5 py-1 font-medium text-ink">
                      <FileText className="size-3.5 text-primary" aria-hidden />
                      {kb.sources_count} source{kb.sources_count === 1 ? "" : "s"}
                    </span>
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-surface-muted px-2.5 py-1 font-medium text-ink">
                      <Layers className="size-3.5 text-primary" aria-hidden />
                      {kb.chunks_count} passage{kb.chunks_count === 1 ? "" : "s"}
                    </span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination page={page} count={list.data.count} onPage={setPage} />
        </>
      )}

      {creating && <NewBase websites={websites.data?.results ?? []} onClose={() => setCreating(false)} />}
    </div>
  );
}
