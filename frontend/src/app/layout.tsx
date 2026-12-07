import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "WikiLens — Hybrid RRF + Rerank Knowledge Engine",
  description: "Parent-Child Wikipedia RAG system with deterministic citation verification",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased bg-slate-950 text-slate-100">{children}</body>
    </html>
  );
}