import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Check, ChevronsUpDown, FolderPlus, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-react'
import { NewProject } from '@/components/shell/NewProjectDialog'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger, MENU_ITEM, Popover, PopoverContent,
  PopoverTrigger,
} from '@/components/ui/menu'
import type { Project } from '@/lib/chats'
import type { Usage } from '@/lib/limits'
import {
  deleteProject, deleteSummary, NAME_MAX, projectCounts, renameProject, startFromTemplate, templateName,
} from '@/lib/projects'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

type Props = {
  sb: SupabaseClient
  projects: Project[]
  current: Project
  /** Template slugs the user may start from (`my_usage().templates`). */
  templates: string[]
  usage?: Usage | null
  rail: boolean
  onChoose: (id: string) => void
  /** Projects changed (renamed, deleted, started); `select`: switch to this one. */
  onChanged: (select?: string) => void
}

type Edit = { kind: 'rename' | 'delete'; project: Project; summary?: string } | null

/** The templates the user has no copy of. Copies keep the template's name, so a name match is the copy; a renamed copy
 * still shows the item, and start_from_template then just returns that copy. */
export function missingTemplates(templates: string[], projects: Project[]): string[] {
  const names = new Set(projects.map((p) => p.name.trim().toLowerCase()))
  return templates.filter((slug) => !names.has(templateName(slug).toLowerCase()))
}

/** Project switcher (design doc §3.1 Flow C): the user's projects, Rename and Delete per project, Start from … */
export function ProjectSwitcher({ sb, projects, current, templates, usage = null, rail, onChoose, onChanged }: Props) {
  const [open, setOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [edit, setEdit] = useState<Edit>(null)
  const [error, setError] = useState('')
  const starts = missingTemplates(templates, projects)

  async function startFrom(slug: string) {
    try {
      const id = await startFromTemplate(sb, slug)
      setOpen(false)
      onChanged(id)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function askDelete(project: Project) {
    setEdit({ kind: 'delete', project })
    try {
      setEdit({ kind: 'delete', project, summary: deleteSummary(await projectCounts(sb, project.id)) })
    } catch (e) {
      setEdit({ kind: 'delete', project, summary: `Its chats, sources and quiz history are deleted too. (${(e as Error).message})` })
    }
  }

  return (
    <>
      <Popover open={open} onOpenChange={(o) => { setOpen(o); setError('') }}>
        <PopoverTrigger aria-label={`Project: ${current.name}`} title={rail ? current.name : undefined}
          className={cn('flex items-center gap-2.5 rounded-lg border border-border bg-white text-left text-sm text-ink',
            'shadow-xs transition-colors hover:border-input', rail ? 'mx-auto size-10 justify-center' : 'h-11 w-full px-2.5', FOCUS)}>
          <Monogram name={current.name} />
          {!rail && <>
            <span className="min-w-0 flex-1 truncate font-medium">{current.name}</span>
            <ChevronsUpDown aria-hidden="true" className="size-4 shrink-0 text-graphite" />
          </>}
        </PopoverTrigger>
        <PopoverContent align="start" className="w-72 p-1.5" aria-label="Projects">
          <p className="px-2.5 pt-1 pb-1.5 text-xs font-medium text-graphite">Projects</p>
          <ul className="flex flex-col gap-px">
            {projects.map((p) => {
              const here = p.id === current.id
              return (
                <li key={p.id} className="group flex items-center rounded-lg hover:bg-accent focus-within:bg-accent">
                  <button type="button" aria-current={here ? 'true' : undefined}
                    onClick={() => { setOpen(false); if (!here) onChoose(p.id) }}
                    className={cn(MENU_ITEM, 'min-w-0 flex-1 bg-transparent focus-visible:bg-transparent', FOCUS)}>
                    <Monogram name={p.name} />
                    <span className={cn('min-w-0 flex-1 truncate', here && 'font-medium')}>{p.name}</span>
                    {here && <Check aria-hidden="true" className="!text-pine" />}
                  </button>
                  <DropdownMenu>
                    <DropdownMenuTrigger aria-label={`More for ${p.name}`}
                      className={cn('mr-1 grid size-7 shrink-0 place-items-center rounded-md text-graphite hover:bg-ink/[0.06]',
                        'hover:text-ink aria-expanded:bg-ink/[0.06]', FOCUS)}>
                      <MoreHorizontal className="size-4" />
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="min-w-36">
                      <DropdownMenuItem onSelect={() => { setOpen(false); setEdit({ kind: 'rename', project: p }) }}>
                        <Pencil />Rename</DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => { setOpen(false); void askDelete(p) }}
                        className="text-red-pencil data-highlighted:bg-red-pencil/[0.07] [&_svg]:text-red-pencil">
                        <Trash2 />Delete</DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </li>
              )
            })}
          </ul>
          <div className="mt-1.5 border-t border-border pt-1.5">
            <button type="button" onClick={() => { setOpen(false); setCreating(true) }} className={cn(MENU_ITEM, FOCUS)}>
              <FolderPlus />New project
            </button>
          </div>
          {starts.length > 0 && (
            <div className="mt-1.5 border-t border-border pt-1.5">
              {starts.map((slug) => (
                <button key={slug} type="button" onClick={() => void startFrom(slug)} className={cn(MENU_ITEM, FOCUS)}>
                  <Plus />Start from {templateName(slug)}
                </button>
              ))}
            </div>
          )}
          {error && <p role="alert" className="px-2.5 py-1.5 text-sm text-destructive">{error}</p>}
        </PopoverContent>
      </Popover>
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
          {creating && <NewProject sb={sb} usage={usage} templates={starts} onCancel={() => setCreating(false)}
            onDone={(id) => { setCreating(false); onChanged(id) }} />}
        </DialogContent>
      </Dialog>
      <ProjectEditDialog sb={sb} edit={edit} onClose={() => setEdit(null)}
        onDone={(deleted) => onChanged(deleted === current.id ? undefined : current.id)} />
    </>
  )
}

/** The project's first letter on a pine-tinted square: the switcher's mark, and all of it on the rail. */
function Monogram({ name }: { name: string }) {
  return (
    <span aria-hidden="true"
      className="grid size-6 shrink-0 place-items-center rounded-md bg-pine/10 font-serif text-[13px] font-medium text-pine">
      {name.trim().charAt(0).toUpperCase() || '·'}
    </span>
  )
}

function ProjectEditDialog({ sb, edit, onClose, onDone }: {
  sb: SupabaseClient; edit: Edit; onClose: () => void; onDone: (deletedId: string | null) => void
}) {
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState<Edit>(null)
  if (edit?.project !== shown?.project || edit?.kind !== shown?.kind) {
    setShown(edit)
    setName(edit?.project.name ?? '')
    setError('')
  }

  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (!edit) return
    setBusy(true)
    try {
      if (edit.kind === 'rename') await renameProject(sb, edit.project.id, name)
      else await deleteProject(sb, edit.project.id)
      onClose()
      onDone(edit.kind === 'delete' ? edit.project.id : null)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const deleting = edit?.kind === 'delete'
  return (
    <Dialog open={edit !== null} onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent>
        <form onSubmit={confirm} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{deleting ? `Delete ${edit?.project.name}?` : 'Rename project'}</DialogTitle>
            <DialogDescription>
              {deleting ? `${edit?.summary ?? 'Counting what it holds…'} This can't be undone.` : `1 to ${NAME_MAX} characters.`}
            </DialogDescription>
          </DialogHeader>
          {!deleting && (
            <div className="flex flex-col gap-2">
              <Label htmlFor="project-name">Name</Label>
              <Input id="project-name" value={name} maxLength={NAME_MAX} required autoFocus
                onChange={(e) => setName(e.target.value)} />
            </div>
          )}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant={deleting ? 'destructive' : 'default'} disabled={busy || (deleting && !edit?.summary)}>
              {deleting ? 'Delete project' : 'Save'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
