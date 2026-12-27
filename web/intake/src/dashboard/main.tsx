import { link, sb, show } from '../page.tsx'
import { SignedIn } from '../SignedIn.tsx'
import { Dashboard } from './Dashboard.tsx'
import './dashboard.css'

show(
  <SignedIn sb={sb} link={link}>
    <Dashboard />
  </SignedIn>,
)
