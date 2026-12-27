export const onHashChange = (notify: () => void) => {
  window.addEventListener('hashchange', notify)
  return () => window.removeEventListener('hashchange', notify)
}

// Only id characters, so a crafted hash can't point the request at another path.
export const selectedId = () => /^#([\w-]+)$/.exec(location.hash)?.[1] ?? null
