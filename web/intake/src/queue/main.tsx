import { link, reconnect, sb, show } from '../page.tsx'
import { App } from './App.tsx'
import './queue.css'

show(<App sb={sb} link={link} reconnect={reconnect} />)
