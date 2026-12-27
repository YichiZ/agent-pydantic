import { link, reconnect, sb, show } from '../page.tsx'
import { SignedIn } from '../SignedIn.tsx'
import { isLocal } from '../site.ts'
import { Viewer } from './Viewer.tsx'

show(
  isLocal() ? (
    <Viewer />
  ) : (
    <SignedIn sb={sb} link={link} reconnect={reconnect}>
      <Viewer />
    </SignedIn>
  ),
)
