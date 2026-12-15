import { ConsoleShell } from "../../components/console-shell";
import "./console.css";

export default function ConsoleLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <ConsoleShell>{children}</ConsoleShell>;
}
