"use client";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";

export default function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]} components={{
        a: (p) => <a href={p.href} target="_blank" rel="noopener noreferrer nofollow">{p.children}</a>,
        // Remote images could leak data to third parties, so they are shown as links.
        img: (p) => <a href={String(p.src ?? "")} target="_blank" rel="noopener noreferrer nofollow">{p.alt || "image"}</a>,
        pre: (p) => (
          <div className="codewrap">
            <button className="copy" onClick={(e) => void navigator.clipboard.writeText(e.currentTarget.nextElementSibling?.textContent ?? "")}>Copy</button>
            <pre>{p.children}</pre>
          </div>
        ),
      }}>{text}</ReactMarkdown>
    </div>
  );
}
