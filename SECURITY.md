# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 2.x.x   | :white_check_mark: |
| 1.x.x   | :x:                |

## Reporting a Vulnerability

If you discover a security vulnerability, please:

1. **Do not** open a public GitHub issue
2. Email security concerns to: pentafive@gmail.com
3. Include detailed steps to reproduce
4. Allow reasonable time for a fix before public disclosure

## Security Considerations

### API Token Handling

- **Integration:** Home Assistant stores the API token or password in its configuration folder, unencrypted, and includes it in backups
- For Docker mode, use environment variables or secrets management
- Never commit `.env` files with real credentials

### Network Security

- Use HTTPS when connecting to ntopng
- Consider running on an isolated network
- The integration does not expose ntopng data externally

## Best Practices

- Regularly update to the latest version
- Use strong API tokens
- Limit ntopng API user permissions to read-only where possible
