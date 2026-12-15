import type { Metadata } from "next";
import "./styles.css";
import { AuthProvider } from "../components/auth-provider";

export const metadata: Metadata = {
  title: "BYOC Platform | Architecture Catalogue",
  description: "Explore, identify, adapt and build cloud infrastructure for your application.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body><AuthProvider>{children}</AuthProvider></body>
    </html>
  );
}
