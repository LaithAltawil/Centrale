import { blocks } from "./text";

/** Text only: nothing in a reply is ever treated as markup. */
export default function Reply({ text }: { text: string }) {
  return (
    <div className="chat-reply">
      {blocks(text).map((block, i) =>
        block.code ? (
          <pre key={i} tabIndex={0}>
            <code>{block.text}</code>
          </pre>
        ) : (
          <p key={i}>
            {block.text
              .split(/(`[^`\n]+`)/)
              .map((part, j) =>
                j % 2 ? <code key={j}>{part.slice(1, -1)}</code> : part,
              )}
          </p>
        ),
      )}
    </div>
  );
}
