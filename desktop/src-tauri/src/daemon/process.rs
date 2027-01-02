// SPDX-License-Identifier: Apache-2.0
//! EOF remains the normal shutdown path. A private non-inheritable Windows job
//! also owns any helpers started by this daemon, even after the daemon exits.
use std::process::{Child, Command};

#[cfg(windows)]
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
#[cfg(windows)]
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

pub(super) struct Process {
    pub child: Child,
    #[cfg(windows)]
    _job: OwnedHandle,
}

impl Process {
    pub fn spawn(command: &mut Command) -> std::io::Result<Self> {
        #[cfg(not(windows))]
        return Ok(Self {
            child: command.spawn()?,
        });

        #[cfg(windows)]
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() {
                return Err(std::io::Error::last_os_error());
            }
            let job = OwnedHandle::from_raw_handle(handle);
            let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                (&raw const limits).cast(),
                std::mem::size_of_val(&limits) as u32,
            ) == 0
            {
                return Err(std::io::Error::last_os_error());
            }
            // Attach before serving any requests. Never enumerate or kill an
            // existing, shared adb server or another user's processes by name.
            let mut child = command.spawn()?;
            if AssignProcessToJobObject(handle, child.as_raw_handle()) == 0 {
                let error = std::io::Error::last_os_error();
                let _ = child.kill();
                let _ = child.wait();
                return Err(error);
            }
            Ok(Self { child, _job: job })
        }
    }
}

#[cfg(all(windows, test))]
#[test]
fn job_reaps_a_grandchild_after_its_parent_exits() {
    use std::{
        env,
        io::{BufRead, BufReader, Read, Write},
        process::Stdio,
        time::Duration,
    };
    use windows_sys::Win32::{
        Foundation::{WAIT_OBJECT_0, WAIT_TIMEOUT},
        System::Threading::{OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE},
    };

    // A self-contained stand-in for the Python daemon and its helper. Only
    // the test executable is launched; no installed or shared ADB is involved.
    let mut command = Command::new(env::current_exe().unwrap());
    command.args([
        "--exact",
        "daemon::process::job_reaps_a_grandchild_after_its_parent_exits",
        "--nocapture",
    ]);
    const STAGE: &str = "NAIWA_TEST_JOB_STAGE";
    match env::var(STAGE).as_deref() {
        Ok("helper") => {
            std::thread::sleep(Duration::from_secs(15));
            return;
        }
        Ok("daemon") => {
            // Simulate starting a helper only once the parent authorizes work.
            std::io::stdin().read_exact(&mut [0]).unwrap();
            let mut helper = command
                .env(STAGE, "helper")
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .spawn()
                .unwrap();
            // The helper must outlive this parent so the job can reap it.
            assert!(helper.try_wait().unwrap().is_none());
            println!("\nhelper={}", helper.id());
            return;
        }
        _ => {}
    }
    let mut task = Process::spawn(
        command
            .env(STAGE, "daemon")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped()),
    )
    .unwrap();
    task.child.stdin.take().unwrap().write_all(&[1]).unwrap();
    let mut output = BufReader::new(task.child.stdout.take().unwrap()).lines();
    let pid = output
        .by_ref()
        .map_while(Result::ok)
        .find_map(|line| line.strip_prefix("helper=")?.parse::<u32>().ok())
        .unwrap();
    assert!(task.child.wait().unwrap().success());
    unsafe {
        let handle = OpenProcess(PROCESS_SYNCHRONIZE, 0, pid);
        assert!(!handle.is_null());
        let helper = OwnedHandle::from_raw_handle(handle);
        assert_eq!(WaitForSingleObject(helper.as_raw_handle(), 0), WAIT_TIMEOUT);
        drop(task);
        assert_eq!(
            WaitForSingleObject(helper.as_raw_handle(), 3000),
            WAIT_OBJECT_0
        );
    }
}
