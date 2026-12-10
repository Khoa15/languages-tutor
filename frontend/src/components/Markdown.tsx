import ReactMarkdown from 'react-markdown'

/** Safe Markdown: raw HTML is never rendered (react-markdown escapes it); external links get noopener. */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="prose-sm space-y-2 [&_li]:ml-5 [&_ol]:list-decimal [&_ul]:list-disc">
      <ReactMarkdown
        skipHtml
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer" className="text-indigo-600 underline">
              {children}
            </a>
          ),
          img: () => null,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}
