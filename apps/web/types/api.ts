export type User = Readonly<{
  created_at: string;
  display_name: string;
  email: string;
  id: string;
  is_active: boolean;
}>;

export type Session = Readonly<{
  expires_at: string;
  user: User;
}>;

export type Workspace = Readonly<{
  created_at: string;
  id: string;
  name: string;
  owner_user_id: string;
  updated_at: string;
}>;

export type WorkspaceList = Readonly<{
  items: readonly Workspace[];
  total: number;
}>;
