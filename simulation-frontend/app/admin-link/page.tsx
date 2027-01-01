export default function AdminLinkSetup() {
  return <main style={{padding: 40}}>
    <h1>Connect the admin console</h1>
    <p>Set ADMIN_CONSOLE_URL to your deployed admin frontend URL in the project environment variables, then redeploy.</p>
    <Link href="/">Return to simulation</Link>
  </main>;
}
import Link from "next/link";
