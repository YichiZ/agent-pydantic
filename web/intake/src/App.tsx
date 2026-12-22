import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useJson, type Job, type JobDetail } from './api.ts'
import { Referral } from './Referral.tsx'
import { ReferralList } from './ReferralList.tsx'

const onHashChange = (notify: () => void) => {
  window.addEventListener('hashchange', notify)
  return () => window.removeEventListener('hashchange', notify)
}
// Only id characters, so a crafted hash can't point the request at another path.
const selectedId = () => /^#([\w-]+)$/.exec(location.hash)?.[1] ?? null

export function App() {
  const id = useSyncExternalStore(onHashChange, selectedId)
  const [reloads, setReloads] = useState(0)
  const list = useJson<Job[]>('/api/jobs', reloads)
  const referral = useJson<JobDetail>(id && `/api/jobs/${id}`, reloads)
  const refresh = () => setReloads((count) => count + 1)
  const main = useRef<HTMLElement>(null)

  // On a narrow screen the list gives way to the referral, so the focus has to move with it.
  useEffect(() => {
    if (id && window.matchMedia?.('(max-width: 1099px)').matches) main.current?.focus()
  }, [id])

  const nothingToPick = !id && !list.loading && !list.data?.length
  return (
    <div className="app" data-view={id ? 'referral' : nothingToPick ? 'list-only' : 'list'}>
      <ReferralList
        jobs={list.data}
        error={list.error}
        loading={list.loading || referral.loading}
        selected={id}
        onRefresh={refresh}
      />
      <main ref={main} tabIndex={-1} aria-label="Referral">
        {id && (
          <div className="back">
            <a href="#">All referrals</a>
            <button type="button" className="plain" onClick={refresh} aria-busy={referral.loading}>
              Refresh
            </button>
          </div>
        )}
        {referral.error && (
          <p className="alert" role="alert">
            {referral.error}
          </p>
        )}
        {referral.data ? (
          <Referral key={`${id} ${referral.data.started_at}`} job={referral.data} />
        ) : (
          !referral.error && (
            <p className="placeholder">
              {id ? 'Loading referral' : 'Choose a referral to see its pages and outcome.'}
            </p>
          )
        )}
      </main>
    </div>
  )
}
