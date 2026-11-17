import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, BookmarkPlus, X } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button, Input } from "@/components/ui";
import { api, ApiError, type SavedView, type ViewKind } from "@/lib/api";

/** Saved searches or filters (D-025): one click opens one; the current one can be saved. */
export function SavedViews({
  kind,
  current,
  onOpen,
}: {
  kind: ViewKind;
  /** What would be saved now; nothing to save when every value is empty. */
  current: Record<string, string>;
  onOpen: (params: Record<string, string>) => void;
}) {
  const queryClient = useQueryClient();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const views = useQuery({
    queryKey: ["views", kind],
    queryFn: () => api.get<SavedView[]>(`/views?kind=${kind}`),
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["views", kind] });
  const save = useMutation({
    mutationFn: () => api.post<SavedView>("/views", { kind, name, params: current }),
    onSuccess: () => {
      setNaming(false);
      setName("");
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.delete<void>(`/views/${id}`),
    onSuccess: refresh,
  });
  const canSave = Object.values(current).some((v) => v.trim());

  function submit(event: FormEvent) {
    event.preventDefault();
    if (name.trim()) save.mutate();
  }

  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="Saved views" role="group">
      {(views.data ?? []).map((view) => (
        <span
          key={view.id}
          className="inline-flex items-center rounded-full border bg-card text-sm"
        >
          <button
            type="button"
            className="inline-flex items-center gap-1.5 py-1 pr-1 pl-3 hover:text-primary"
            onClick={() => onOpen(view.params)}
          >
            <Bookmark className="size-3.5 text-muted-foreground" />
            {view.name}
          </button>
          <button
            type="button"
            aria-label={`Delete the view ${view.name}`}
            className="rounded-full p-1.5 text-muted-foreground hover:text-foreground"
            onClick={() => remove.mutate(view.id)}
          >
            <X className="size-3" />
          </button>
        </span>
      ))}
      {naming ? (
        <form onSubmit={submit} className="flex items-center gap-2">
          <Input
            autoFocus
            aria-label="Name for this view"
            placeholder="Name"
            maxLength={80}
            className="h-8 w-44"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setNaming(false)}
          />
          <Button type="submit" size="sm" disabled={!name.trim() || save.isPending}>
            Save
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setNaming(false)}>
            Cancel
          </Button>
        </form>
      ) : (
        <Button variant="ghost" size="sm" disabled={!canSave} onClick={() => setNaming(true)}>
          <BookmarkPlus /> Save this view
        </Button>
      )}
      {(save.isError || remove.isError) && (
        <p role="alert" className="text-sm text-danger">
          {(save.error ?? remove.error) instanceof ApiError
            ? (save.error ?? remove.error)!.message
            : "It didn't work."}
        </p>
      )}
    </div>
  );
}
