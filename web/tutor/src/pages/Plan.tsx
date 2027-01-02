import { Page } from '@/components/shell/Page'

/** Plan is not built yet (§3.2.3): a calm placeholder. */
export function Plan() {
  return (
    <Page title="Plan" tag="Coming soon">
      <div className="max-w-[34rem]">
        <p className="font-serif text-xl leading-relaxed text-ink">
          A study plan made from your knowledge base: what to read next, when to come back to a topic, and which quiz
          questions are worth another try.
        </p>
        <p className="mt-5 text-sm leading-relaxed text-graphite">
          Until then, ask the tutor in the chat to quiz you on anything in this project. Your scores already count
          toward the plan.
        </p>
      </div>
    </Page>
  )
}
