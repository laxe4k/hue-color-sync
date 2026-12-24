const $ = (id) => document.getElementById(id);

$("reveal").addEventListener("change", (e) => {
  $("password").type = e.target.checked ? "text" : "password";
});

$("login").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  $("submit").disabled = true;
  $("submit").textContent = "Connexion…";
  try {
    const res = await fetch("/api/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ user: $("username").value, password: $("password").value }),
    });
    if (res.ok) {
      // Remasqué, pour que le navigateur propose d'enregistrer le mot de passe.
      $("password").type = "password";
      location.replace("/");
      return;
    }
    const { error } = await res.json().catch(() => ({}));
    $("login-error").textContent = error ?? `Erreur ${res.status}`;
    $("password").select();
  } catch {
    $("login-error").textContent = "Serveur injoignable. Réessayez.";
  }
  $("submit").disabled = false;
  $("submit").textContent = "Se connecter";
});

/** Teinte la favicon ; ne la remplace que si la couleur a changé. */
function tintIcon(color) {
  const icon = document.querySelector("link[rel=icon]");
  const href = icon.href.replace(/%23[0-9a-f]{6}/i, `%23${color.slice(1)}`);
  if (icon.href !== href) icon.href = href;
}

/** Suit la couleur de la pochette en cours, même onglet masqué pour la favicon. */
async function followColor() {
  try {
    const { color } = await (await fetch("/api/color")).json();
    if (color) {
      document.documentElement.style.setProperty("--glow", color);
      tintIcon(color);
    }
  } catch {
    // Décoratif : on garde la couleur affichée.
  }
  setTimeout(followColor, 1000);
}
followColor();
