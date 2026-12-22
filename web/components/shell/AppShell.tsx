import Sidebar from "./Sidebar";

// Page frame for every logged-in page: fixed sidebar on the left, light content area on the right.
export default function AppShell({ email, admin, children }: { email: string; admin: boolean; children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-[#f6f7fb]">
      <Sidebar email={email} admin={admin} />
      <div className="pl-60">
        <div className="mx-auto max-w-[1600px] p-6">{children}</div>
      </div>
    </div>
  );
}
