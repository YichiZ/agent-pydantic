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
