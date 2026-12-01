import type { Metadata, Viewport } from "next";
import "./globals.css";
import { PWA } from "@/components/PWA";
export const metadata: Metadata = { title: "Cuadrano", manifest: "/manifest.webmanifest", applicationName: "Cuadrano", appleWebApp: { capable: true, title: "Cuadrano", statusBarStyle: "default" }, icons: { icon: [{ url: "/favicon.svg", type: "image/svg+xml" }, { url: "/favicon.png", type: "image/png", media: "(prefers-color-scheme: light)" }, { url: "/favicon-dark.png", type: "image/png", media: "(prefers-color-scheme: dark)" }, { url: "/favicon.ico", sizes: "any" }], apple: "/apple-touch-icon.png" }, robots: { index: false } };
export const viewport: Viewport = { themeColor: [{ media: "(prefers-color-scheme: light)", color: "#ffffff" }, { media: "(prefers-color-scheme: dark)", color: "#000000" }] };
const themeScript = `try{var t=localStorage.getItem('cuadrano-theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t)}catch(e){}`;
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es"><head>
      <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      <link rel="preconnect" href="https://fonts.googleapis.com" /><link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
      <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet" />
    </head><body>{children}<PWA /></body></html>
  );
}
