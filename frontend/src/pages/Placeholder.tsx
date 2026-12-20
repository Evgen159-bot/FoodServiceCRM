export default function Placeholder({ title, text }: { title: string; text: string }) {
  return (
    <>
      <header className="page-head">
        <div>
          <h1>{title}</h1>
          <p className="muted">Раздел в разработке</p>
        </div>
      </header>
      <section className="card pad">
        <p>{text}</p>
      </section>
    </>
  );
}
