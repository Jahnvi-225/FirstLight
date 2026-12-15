import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FirstLight",
  description: "AI-assisted DevOps investigation platform",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="dark" suppressHydrationWarning>
      <body>
        {/* theme init must run before paint; kept in body (not head) so
            browser-extension-injected head scripts can't cause hydration
            mismatches */}
        <script
          dangerouslySetInnerHTML={{
            __html: `try{var t=localStorage.getItem('opspilot-theme');if(t==='light')document.documentElement.dataset.theme='light'}catch(e){}`,
          }}
        />
        {children}
      </body>
    </html>
  );
}
