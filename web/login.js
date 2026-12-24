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

/** Suit la couleur de la pochette en cours. */
async function followColor() {
  if (!document.hidden) {
    try {
      const { color } = await (await fetch("/api/color")).json();
      if (color) document.documentElement.style.setProperty("--glow", color);
    } catch {
      // Décoratif : on garde la couleur affichée.
    }
  }
  setTimeout(followColor, 1000);
}
followColor();
