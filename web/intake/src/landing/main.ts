import { nextPage } from './nextPage.ts'

const leave = () => {
  const next = nextPage()
  if (next) location.replace(next)
}
leave()
window.addEventListener('hashchange', leave) // an old link pasted into this tab doesn't load the page again
