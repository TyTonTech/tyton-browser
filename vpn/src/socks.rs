//! How the browser says where it wants to go: SOCKS 5 (RFC 1928), with a name and a password
//! (RFC 1929). The password is the secret. The name is the website that the connection is for.

use std::io::{Error, ErrorKind, Result};
use std::net::{Ipv4Addr, Ipv6Addr};

use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};

/// Answers to a request.
pub const OPEN: u8 = 0;
pub const UNREACHABLE: u8 = 4;
const UNKNOWN_COMMAND: u8 = 7;
const UNKNOWN_ADDRESS: u8 = 8;

const VERSION: u8 = 5;
const WITH_PASSWORD: u8 = 2;
const NO_WAY_IN: u8 = 0xff;
const CONNECT: u8 = 1;

#[derive(Debug, PartialEq)]
pub struct Request {
    pub website: String,
    pub host: String,
    pub port: u16,
}

/// Reads everything up to the request. Turns those away who don't know the secret.
pub async fn greet<S: AsyncRead + AsyncWrite + Unpin>(stream: &mut S, secret: &str) -> Result<Request> {
    expect(stream, VERSION).await?;
    if !text(stream).await?.contains(&WITH_PASSWORD) {
        stream.write_all(&[VERSION, NO_WAY_IN]).await?;
        return Err(refused("no password"));
    }
    stream.write_all(&[VERSION, WITH_PASSWORD]).await?;
    expect(stream, 1).await?;
    let website = words(text(stream).await?)?;
    let password = text(stream).await?;
    if !same(&password, secret.as_bytes()) {
        stream.write_all(&[1, 1]).await?;
        return Err(refused("wrong password"));
    }
    stream.write_all(&[1, 0]).await?;

    expect(stream, VERSION).await?;
    let command = stream.read_u8().await?;
    stream.read_u8().await?; // has no meaning
    let host = match stream.read_u8().await? {
        1 => Ipv4Addr::from(stream.read_u32().await?).to_string(),
        3 => words(text(stream).await?)?,
        4 => Ipv6Addr::from(stream.read_u128().await?).to_string(),
        _ => {
            answer(stream, UNKNOWN_ADDRESS).await?;
            return Err(refused("unknown kind of address"));
        }
    };
    let port = stream.read_u16().await?;
    if command != CONNECT {
        answer(stream, UNKNOWN_COMMAND).await?;
        return Err(refused("not a connection"));
    }
    Ok(Request { website, host, port })
}

pub async fn answer<S: AsyncWrite + Unpin>(stream: &mut S, answer: u8) -> Result<()> {
    // The rest is an address that nobody needs.
    stream.write_all(&[VERSION, answer, 0, 1, 0, 0, 0, 0, 0, 0]).await?;
    stream.flush().await
}

async fn expect<S: AsyncRead + Unpin>(stream: &mut S, byte: u8) -> Result<()> {
    match stream.read_u8().await? {
        read if read == byte => Ok(()),
        _ => Err(refused("not SOCKS 5")),
    }
}

/// Its length comes first, in one byte.
async fn text<S: AsyncRead + Unpin>(stream: &mut S) -> Result<Vec<u8>> {
    let mut text = vec![0; stream.read_u8().await?.into()];
    stream.read_exact(&mut text).await?;
    Ok(text)
}

fn words(text: Vec<u8>) -> Result<String> {
    String::from_utf8(text).map_err(|_| refused("not text"))
}

/// Takes the same time wherever the first difference is.
fn same(one: &[u8], other: &[u8]) -> bool {
    one.len() == other.len() && one.iter().zip(other).fold(0, |all, (a, b)| all | (a ^ b)) == 0
}

fn refused(why: &str) -> Error {
    Error::new(ErrorKind::InvalidData, why)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What comes of these bytes, and what was answered.
    async fn try_with(bytes: &[u8]) -> (Result<Request>, Vec<u8>) {
        let (mut near, mut far) = tokio::io::duplex(1024);
        near.write_all(bytes).await.unwrap();
        near.shutdown().await.unwrap();
        let result = greet(&mut far, "secret").await;
        drop(far);
        let mut answers = Vec::new();
        near.read_to_end(&mut answers).await.unwrap();
        (result, answers)
    }

    fn hello(password: &str) -> Vec<u8> {
        let mut bytes = vec![5, 1, 2, 1, 4];
        bytes.extend(b"site");
        bytes.push(password.len() as u8);
        bytes.extend(password.as_bytes());
        bytes
    }

    fn asking(rest: &[u8]) -> Vec<u8> {
        [hello("secret"), rest.to_vec()].concat()
    }

    fn to(host: &str, port: u16) -> Request {
        Request { website: "site".into(), host: host.into(), port }
    }

    #[tokio::test]
    async fn names_stay_names() {
        let (request, answers) = try_with(&asking(b"\x05\x01\x00\x03\x0bexample.com\x01\xbb")).await;
        assert_eq!(request.unwrap(), to("example.com", 443));
        assert_eq!(answers, [5, 2, 1, 0]);
    }

    #[tokio::test]
    async fn plain_addresses_work_too() {
        let (request, _) = try_with(&asking(&[5, 1, 0, 1, 9, 9, 9, 9, 0, 80])).await;
        assert_eq!(request.unwrap(), to("9.9.9.9", 80));
        let mut six = vec![5, 1, 0, 4];
        six.extend(Ipv6Addr::LOCALHOST.octets());
        six.extend([0, 80]);
        assert_eq!(try_with(&asking(&six)).await.0.unwrap(), to("::1", 80));
    }

    #[tokio::test]
    async fn strangers_are_turned_away() {
        for password in ["", "secre", "secret2", "Secret"] {
            let (request, answers) = try_with(&hello(password)).await;
            assert!(request.is_err());
            assert_eq!(answers, [5, 2, 1, 1]);
        }
        let (request, answers) = try_with(&[5, 1, 0]).await; // wants in without a password
        assert!(request.is_err());
        assert_eq!(answers, [5, 0xff]);
    }

    #[tokio::test]
    async fn other_wishes_are_refused() {
        let (request, answers) = try_with(&asking(&[5, 3, 0, 1, 9, 9, 9, 9, 0, 80])).await; // UDP
        assert!(request.is_err());
        assert_eq!(answers[4..6], [5, UNKNOWN_COMMAND]);
        assert!(try_with(b"GET / HTTP/1.1\r\n\r\n").await.0.is_err());
        assert!(try_with(&asking(&[5, 1, 0, 3, 200, b'a'])).await.0.is_err()); // ends too early
    }
}
