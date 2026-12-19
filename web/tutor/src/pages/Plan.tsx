import { Page } from '@/components/shell/Page'

/** Plan is not built yet (§3.2.3): a calm placeholder. */
export function Plan() {
  return (
    <Page title="Plan" tag="Coming soon">
      <div className="max-w-xl space-y-4 text-[15px] leading-relaxed text-ink/85">
        <p>
          A study plan made from your knowledge base: what to read next, when to come back to a topic, and which quiz
          questions are worth another try.
        </p>
        <p className="text-graphite">
          Until then, ask the tutor in the chat to quiz you on anything in this project. Your scores already count
          toward the plan.
        </p>
      </div>
    </Page>
  )
}
