import type { UserState } from "../../lib/approval";

export interface AccountProfileView {
  email: string;
  name: string;
  role: string | null;
  createdAt: number | Date | null;
  state: UserState;
}
