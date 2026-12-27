import { link, reconnect, sb, show } from '../page.tsx'
import { SignedIn } from '../SignedIn.tsx'
import { Dashboard } from './Dashboard.tsx'
import './dashboard.css'

show(
  <SignedIn sb={sb} link={link} reconnect={reconnect}>
    <Dashboard />
  </SignedIn>,
)
