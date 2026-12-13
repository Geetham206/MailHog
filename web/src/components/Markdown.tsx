import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Renders agent/PRD markdown. Raw HTML is not rendered (react-markdown default), so text stays data. */
export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={`md ${className ?? ""}`}>
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{children}</ReactMarkdown>
    </div>
  );
}
