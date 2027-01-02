/** Back and Forward between two addresses that differ in more than the hash send only `popstate`. */
export const onAddressChange = (notify: () => void) => {
  window.addEventListener('hashchange', notify)
  window.addEventListener('popstate', notify)
  return () => {
    window.removeEventListener('hashchange', notify)
    window.removeEventListener('popstate', notify)
  }
}

/** Changes the address without a new step in the history, and says so, which the browser doesn't. */
export const replaceAddress = (url: string) => {
  history.replaceState(history.state, '', url)
  window.dispatchEvent(new PopStateEvent('popstate', { state: history.state }))
}

// Only id characters, so a crafted hash can't point the request at another path.
export const selectedId = () => /^#([\w-]+)$/.exec(location.hash)?.[1] ?? null

/** Moves the focus to the row of the referral that was open. False if the list on screen doesn't have it. */
export function focusRow(id: string | undefined): boolean {
  const row = id && document.querySelector<HTMLElement>(`.jobs a[href="#${id}"]`)
  if (!row) return false
  row.focus()
  // A link to "#" makes the browser scroll to the top just after this.
  requestAnimationFrame(() => row.scrollIntoView?.({ block: 'nearest' }))
  return true
}
