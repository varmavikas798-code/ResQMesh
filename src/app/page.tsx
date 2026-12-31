import Image from "next/image";
import Link from "next/link";

export default function HomePage() {
  return (
    <main className="public-home">
      <header className="public-header">
        <Link className="public-brand" href="/">
          <Image src="/resqnet-logo.svg" width={38} height={38} alt="" unoptimized />
          ResQNet
        </Link>
        <Link className="public-admin" href="/admin">Admin dashboard</Link>
      </header>
      <section className="public-hero">
        <p className="eyebrow">EMERGENCY RESPONSE</p>
        <h1>ResQNet</h1>
        <p>Emergency response coordination and responder support.</p>
        <Link className="public-admin" href="/admin">Open admin dashboard →</Link>
      </section>
    </main>
  );
}
