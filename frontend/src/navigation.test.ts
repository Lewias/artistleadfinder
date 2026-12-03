import { describe, expect, it } from 'vitest';
import { homePage, pages, workspacePages } from './navigation';
describe('desktop navigation contract', () => {
  it('exposes the required sections with distinct identities', () => {
    expect(pages.map(page => page.id)).toEqual([
      'discovery',
      'spotify',
      'profiles',
      'instagram-warmup',
      'scheduled',
      'leads',
      'history',
      'dashboard',
      'crm',
      'crm-users',
      'imessage',
      'imessage-templates',
      'imessage-log',
      'imessage-dialogs',
      'imessage-crm',
      'imessage-crm-users',
      'email',
      'email-accounts',
      'email-warmup',
      'email-crm',
      'threads',
      'threads-accounts',
      'assistant',
      'admin',
      'settings',
    ]);
    expect(pages.filter(page => page.placement === 'footer').map(page => page.id)).toEqual([
      'admin',
      'settings',
    ]);
    expect(new Set(pages.map(page => page.id)).size).toBe(25);
  });
  it('puts chat first and makes the artist database independent of the selected channel', () => {
    expect(homePage).toBe('assistant');
    expect(workspacePages.map(page => page.id)).toEqual(['assistant', 'scheduled', 'leads']);
    expect(workspacePages.every(page => page.placement === 'workspace')).toBe(true);
  });
  it('splits the remaining sections between the four channels', () => {
    const main = (channel: string) =>
      pages.filter(page => page.placement === 'main' && page.channel === channel).map(page => page.id);
    expect(main('imessage')).toEqual([
      'imessage',
      'imessage-templates',
      'imessage-log',
      'imessage-dialogs',
      'imessage-crm',
      'imessage-crm-users',
    ]);
    expect(main('email')).toEqual(['email', 'email-accounts', 'email-warmup', 'email-crm']);
    expect(main('threads')).toEqual(['threads', 'threads-accounts']);
    expect(main('instagram')).toHaveLength(8);
    // CRM and the other users' CRM close the list of each channel.
    expect(main('instagram').slice(-2)).toEqual(['crm', 'crm-users']);
  });
});
