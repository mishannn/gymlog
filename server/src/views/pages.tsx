/**
 * Public entry point for the server-rendered auth pages. The actual page
 * assemblies live in `./auth/pages`; routes keep importing this module.
 */
export {
  ConsentPage,
  HomePage,
  MessagePage,
  RegisterPage,
  RegisterSuccessPage,
  SignInPage,
} from "./auth";
