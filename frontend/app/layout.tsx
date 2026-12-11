import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Syllabot",
  description: "Ask questions about your course materials, with page citations",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
